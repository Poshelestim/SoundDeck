"""Shared test helpers.
RU: Общие вспомогательные функции для тестов.
"""

from __future__ import annotations

import io
import wave


def make_wav_bytes(seconds: float = 0.05, rate: int = 8000) -> bytes:
    """Build a tiny valid WAV blob for upload/API tests.
    RU: Собирает маленький валидный WAV для тестов загрузки/API.
    """
    buf = io.BytesIO()
    nframes = max(1, int(seconds * rate))
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * nframes)
    return buf.getvalue()
