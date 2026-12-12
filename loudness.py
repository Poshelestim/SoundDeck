"""Measure integrated loudness (FFmpeg loudnorm) and map it to track.volume.
RU: Измеряет интегральную громкость (FFmpeg loudnorm) и переводит в track.volume.
"""

from __future__ import annotations

import json
import logging
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from sound_manager import (
    DEFAULT_TRACK_VOLUME,
    MAX_TRACK_VOLUME,
    MIN_TRACK_VOLUME,
    SoundManager,
)

logger = logging.getLogger("sounddeck.loudness")

# Discord/voice-friendly default target (EBU R128 streaming-ish).
# RU: Цель по умолчанию, удобная для Discord/voice (близко к streaming EBU R128).
DEFAULT_TARGET_LUFS = -16.0
# Soft floor/ceiling for the editable global target (UI + API clamp).
# RU: Мягкий пол/потолок редактируемой глобальной цели (clamp в UI + API).
MIN_TARGET_LUFS = -50.0
MAX_TARGET_LUFS = 0.0

# Reject absurd scanner readings (silence / broken decode).
# RU: Отбрасываем абсурдные показания сканера (тишина / битый decode).
_MIN_MEASURABLE_LUFS = -70.0
_MAX_MEASURABLE_LUFS = 0.0

# FFmpeg loudnorm print_format=json lands in stderr amid other log lines.
# RU: JSON loudnorm print_format=json попадает в stderr среди прочих строк лога.
_LOUDNORM_JSON_RE = re.compile(
    r"\{\s*\"input_i\"\s*:\s*\"[^\"]+\".*?\}",
    re.DOTALL,
)


def clamp_target_lufs(raw: Any) -> float:
    """Parse and clamp the global loudness target into a sensible LUFS range.
    RU: Парсит и ограничивает глобальную цель громкости в разумный диапазон LUFS.

    Used by SoundManager.set_target_lufs / GET settings defaults for the UI.
    RU: Используется SoundManager.set_target_lufs / defaults в GET settings для UI.
    """
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("targetLufs must be a number") from exc
    # NaN is not a usable LUFS target.
    # RU: NaN — недопустимая цель LUFS.
    if value != value:
        raise ValueError("targetLufs must be a number")
    return max(MIN_TARGET_LUFS, min(MAX_TARGET_LUFS, value))


def volume_for_lufs(
    measured_lufs: float,
    target_lufs: float = DEFAULT_TARGET_LUFS,
) -> float:
    """Convert measured→target LUFS delta into a linear PCM gain (clamped 0–2).
    RU: Переводит разницу measured→target LUFS в линейный PCM gain (0–2).

    gain = 10 ** ((target - measured) / 20); quieter clips get gain > 1.
    This is what Discord PCMVolumeTransformer / HTML audio expect as volume.
    RU: gain = 10 ** ((target - measured) / 20); тихие клипы получают gain > 1.
    Именно такой линейный множитель ждут PCMVolumeTransformer / HTML audio.
    """
    delta_db = float(target_lufs) - float(measured_lufs)
    gain = 10 ** (delta_db / 20.0)
    # Non-finite gain → keep unity so upload still succeeds.
    # RU: Неконечный gain → оставляем 1.0, чтобы загрузка всё равно прошла.
    if gain != gain or math.isinf(gain):
        return DEFAULT_TRACK_VOLUME
    return max(MIN_TRACK_VOLUME, min(MAX_TRACK_VOLUME, gain))


def _extract_loudnorm_json(stderr: str) -> dict[str, Any] | None:
    """Pull the loudnorm print_format=json object from FFmpeg stderr.
    RU: Достаёт объект loudnorm print_format=json из stderr FFmpeg.

    Returns None when the JSON block is missing or malformed.
    RU: Возвращает None, если JSON-блок отсутствует или битый.
    """
    match = _LOUDNORM_JSON_RE.search(stderr or "")
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def measure_integrated_lufs(
    path: str | Path,
    *,
    ffmpeg_bin: str | None = None,
    timeout_sec: float = 60.0,
) -> float | None:
    """Run a one-pass loudnorm scan; return input_i LUFS or None on failure.
    RU: Однопроходный loudnorm-скан; возвращает input_i LUFS или None при ошибке.

    Does not re-encode or rewrite the file — analysis only (-f null -).
    Missing ffmpeg / timeout / unusable input_i all return None (caller keeps volume=1.0).
    RU: Не перекодирует и не перезаписывает файл — только анализ (-f null -).
    Нет ffmpeg / таймаут / непригодный input_i → None (вызывающий оставляет volume=1.0).
    """
    audio = Path(path)
    if not audio.is_file():
        logger.warning("Loudness measure skipped — missing file %s", audio)
        return None

    binary = ffmpeg_bin or shutil.which("ffmpeg")
    if not binary:
        logger.warning("Loudness measure skipped — ffmpeg not on PATH")
        return None

    # print_format=json emits input_i without applying a permanent loudnorm encode.
    # I=/TP=/LRA= only affect the reported output_* fields; we use input_i.
    # RU: print_format=json отдаёт input_i без постоянного loudnorm-перекодирования.
    # I=/TP=/LRA= влияют на output_*; нам нужен input_i.
    cmd = [
        binary,
        "-hide_banner",
        "-nostats",
        "-i",
        str(audio),
        "-af",
        f"loudnorm=I={DEFAULT_TARGET_LUFS}:TP=-1.5:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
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
        logger.warning("Loudness measure failed for %s: %s", audio, exc)
        return None

    payload = _extract_loudnorm_json(result.stderr)
    if not payload:
        logger.warning(
            "Loudness measure: no loudnorm JSON for %s (rc=%s)",
            audio,
            result.returncode,
        )
        return None

    raw_i = payload.get("input_i")
    try:
        measured = float(raw_i)
    except (TypeError, ValueError):
        logger.warning("Loudness measure: bad input_i %r for %s", raw_i, audio)
        return None
    # Guard NaN/inf before the usable-range check.
    # RU: Отсекаем NaN/inf до проверки рабочего диапазона.
    if measured != measured or math.isinf(measured):
        return None
    if measured < _MIN_MEASURABLE_LUFS or measured > _MAX_MEASURABLE_LUFS:
        logger.info(
            "Loudness measure: input_i=%.2f out of usable range for %s",
            measured,
            audio,
        )
        return None
    return measured


def suggest_volume_for_file(
    path: str | Path,
    target_lufs: float = DEFAULT_TARGET_LUFS,
    *,
    ffmpeg_bin: str | None = None,
) -> float | None:
    """Measure file loudness and return clamped track.volume, or None if unusable.
    RU: Измеряет громкость файла и возвращает clamped track.volume, или None.

    Orchestrates measure_integrated_lufs → volume_for_lufs → SoundManager.clamp_volume.
    Callers (global upload autoLoudness setting) treat None as “keep default 1.0”.
    RU: Связывает measure_integrated_lufs → volume_for_lufs → SoundManager.clamp_volume.
    Вызывающие (глобальный autoLoudness при загрузке) трактуют None как «оставить 1.0».
    """
    measured = measure_integrated_lufs(path, ffmpeg_bin=ffmpeg_bin)
    if measured is None:
        return None
    return SoundManager.clamp_volume(volume_for_lufs(measured, target_lufs))
