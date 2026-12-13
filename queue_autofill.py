"""Autoplay: pick the next library track for direct now-playing (SOU-69).
RU: Автовоспроизведение: выбор следующего трека сразу в now-playing (SOU-69).

Triggered from the idle pump when pending is empty (after a track ends or when
nothing is playing). Does **not** enqueue into pending — manual queue stays for
user-enqueued tracks only. Tag/random pool matches POST /api/queue/random.
RU: Срабатывает из idle pump при пустом pending (после конца трека или когда
ничего не играет). **Не** ставит в pending — ручная очередь только для
пользовательских треков. Пул тегов/random как POST /api/queue/random.
"""

from __future__ import annotations

import logging
import random
from typing import Any

from sound_manager import SoundManager

logger = logging.getLogger("sounddeck.autofill")


def pick_autofill_track(
    sounds: SoundManager,
    *,
    rng: random.Random | None = None,
) -> dict[str, Any] | None:
    """If autoplay is on, return one random library track from the autoplay pool.
    RU: Если автовоспроизведение вкл — один случайный трек из пула autoplay.

    Respects persisted ``autoFillTags`` (OR filter; empty → full library), same
    semantics as POST /api/queue/random. Returns ``None`` when disabled or the
    pool is empty. Does not mutate the play queue.
    RU: Учитывает сохранённые ``autoFillTags`` (OR; пусто → вся библиотека), та же
    семантика что POST /api/queue/random. ``None`` если выкл или пул пуст.
    Очередь воспроизведения не меняет.
    """
    if not sounds.get_auto_fill_queue():
        return None

    tags = sounds.get_auto_fill_tags()
    pool = sounds.list_tracks(tags=tags or None)
    if not pool:
        logger.info(
            "Autoplay skipped: no tracks%s",
            f" matching tags {tags!r}" if tags else " in library",
        )
        return None

    picker = rng if rng is not None else random
    track = picker.choice(pool)
    logger.info(
        "Autoplay picked track id=%s tags=%s",
        track.get("id"),
        tags or "all",
    )
    return track


def autofill_pool_available(sounds: SoundManager) -> bool:
    """True when autoplay is on and at least one matching library track exists.
    RU: True, если автовоспроизведение вкл и есть хотя бы один подходящий трек.
    """
    if not sounds.get_auto_fill_queue():
        return False
    tags = sounds.get_auto_fill_tags()
    return bool(sounds.list_tracks(tags=tags or None))


def autofill_settings_snapshot(sounds: SoundManager) -> dict[str, Any]:
    """Compact autoplay fields for API/tests (subset of get_settings).
    RU: Компактные поля autoplay для API/тестов (подмножество get_settings).
    """
    return {
        "autoFillQueue": sounds.get_auto_fill_queue(),
        "autoFillTags": sounds.get_auto_fill_tags(),
    }
