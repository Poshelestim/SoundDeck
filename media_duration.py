"""Probe audio duration via ffprobe (preferred) or ffmpeg stderr.
RU: Определяет длительность аудио через ffprobe (предпочтительно) или stderr ffmpeg.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger("sounddeck.media_duration")

# ffmpeg -i prints "Duration: HH:MM:SS.xx" on stderr when probing.
# RU: ffmpeg -i печатает «Duration: HH:MM:SS.xx» в stderr при зондировании.
_FFMPEG_DURATION_RE = re.compile(
    r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)


def probe_duration_seconds(
    path: str | Path,
    *,
    ffprobe_bin: str | None = None,
    ffmpeg_bin: str | None = None,
    timeout_sec: float = 15.0,
) -> float | None:
    """Return media duration in seconds, or None when probing fails.
    RU: Возвращает длительность медиа в секундах, или None при сбое зондирования.

    Tries ffprobe format=duration first; falls back to parsing ffmpeg -i stderr.
    Missing binaries / unreadable files / non-positive values all return None.
    RU: Сначала ffprobe format=duration; иначе парсинг stderr ffmpeg -i.
    Нет бинарников / нечитаемый файл / неположительные значения → None.
    """
    audio = Path(path)
    if not audio.is_file():
        logger.warning("Duration probe skipped — missing file %s", audio)
        return None

    probed = _probe_with_ffprobe(
        audio,
        ffprobe_bin=ffprobe_bin,
        timeout_sec=timeout_sec,
    )
    if probed is not None:
        return probed

    return _probe_with_ffmpeg(
        audio,
        ffmpeg_bin=ffmpeg_bin,
        timeout_sec=timeout_sec,
    )


def _probe_with_ffprobe(
    audio: Path,
    *,
    ffprobe_bin: str | None,
    timeout_sec: float,
) -> float | None:
    """Ask ffprobe for format.duration as a bare float string.
    RU: Спрашивает у ffprobe format.duration как голую float-строку.
    """
    binary = ffprobe_bin or shutil.which("ffprobe")
    if not binary:
        return None

    cmd = [
        binary,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio),
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("ffprobe duration failed for %s: %s", audio, exc)
        return None

    raw = (result.stdout or "").strip().splitlines()
    if not raw:
        logger.debug(
            "ffprobe returned no duration for %s (rc=%s)",
            audio,
            result.returncode,
        )
        return None
    return _positive_seconds(raw[0], source="ffprobe", path=audio)


def _probe_with_ffmpeg(
    audio: Path,
    *,
    ffmpeg_bin: str | None,
    timeout_sec: float,
) -> float | None:
    """Parse Duration from ffmpeg -i stderr (no decode of the full stream).
    RU: Парсит Duration из stderr ffmpeg -i (без полного декода потока).
    """
    binary = ffmpeg_bin or shutil.which("ffmpeg")
    if not binary:
        logger.warning("Duration probe skipped — neither ffprobe nor ffmpeg on PATH")
        return None

    # -i alone exits non-zero (no output muxer); Duration still lands in stderr.
    # RU: Один -i завершается с ошибкой (нет muxer); Duration всё равно в stderr.
    cmd = [binary, "-hide_banner", "-nostdin", "-i", str(audio)]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("ffmpeg duration failed for %s: %s", audio, exc)
        return None

    match = _FFMPEG_DURATION_RE.search(result.stderr or "")
    if not match:
        logger.warning("ffmpeg duration: no Duration line for %s", audio)
        return None
    hours, minutes, seconds = match.groups()
    try:
        total = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except (TypeError, ValueError):
        return None
    return _positive_seconds(total, source="ffmpeg", path=audio)


def _positive_seconds(
    raw: float | str,
    *,
    source: str,
    path: Path,
) -> float | None:
    """Parse and accept only finite, strictly positive durations.
    RU: Парсит и принимает только конечные строго положительные длительности.
    """
    try:
        value = float(raw)
    except (TypeError, ValueError):
        logger.warning("%s duration: bad value %r for %s", source, raw, path)
        return None
    # Reject NaN / inf / zero / negative (N/A often becomes nan via float).
    # RU: Отбрасываем NaN / inf / ноль / отрицательные (N/A часто даёт nan).
    if value != value or value <= 0.0:
        logger.debug("%s duration unusable (%r) for %s", source, raw, path)
        return None
    # Cap absurd values so a bad probe cannot break UI math.
    # RU: Ограничиваем абсурдные значения, чтобы битый probe не ломал UI.
    if value > 24 * 3600:
        logger.warning("%s duration too large (%.1f) for %s", source, value, path)
        return None
    return value
