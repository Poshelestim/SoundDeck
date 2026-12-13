"""Auto-fill an empty pending play queue from the library (SOU-32 / SOU-45 / SOU-64).
RU: Автозаполнение пустой ожидающей очереди из библиотеки (SOU-32 / SOU-45 / SOU-64).

Triggered from the idle pump (stall prevention) and from queue-change / settings
enable paths so pending is topped up even while a track is still playing.
RU: Срабатывает из idle pump (анти-простой) и из путей queue-change / включения
в settings, чтобы pending добирался даже пока трек ещё играет.
"""

from __future__ import annotations

import logging
import random
from typing import Any

from queue_service import QueueService
from sound_manager import SoundManager

logger = logging.getLogger("sounddeck.autofill")

# When auto-fill is on and pending is empty, enqueue this many tracks (SOU-64).
# RU: При вкл. auto-fill и пустом pending ставим столько треков (SOU-64).
AUTOFILL_PENDING_TARGET = 1


def try_autofill_empty_queue(
    queue: QueueService,
    sounds: SoundManager,
    *,
    rng: random.Random | None = None,
) -> int:
    """If auto-fill is on and pending is empty, top up to one pending item.
    RU: Если автозаполнение вкл и pending пуст — добрать до одного pending-элемента.

    Respects persisted ``autoFillTags`` (OR filter; empty → full library), same
    semantics as POST /api/queue/random. Picks a random sample without replacement
    when the pool is large enough; if the pool is smaller than needed slots, uses
    the whole pool (no padding with duplicates in one batch).
    Never exceeds the pending cap. Returns the number of items enqueued (0 when
    disabled, already non-empty, or no matching tracks).
    RU: Учитывает сохранённые ``autoFillTags`` (OR; пусто → вся библиотека), та же
    семантика что POST /api/queue/random. Без повторов в одном batch при достаточном
    пуле; если пул меньше нужных слотов — весь пул (без добивки дублями).
    Никогда не превышает лимит pending. Возвращает число добавленных (0 если
    выкл, очередь уже не пуста, или нет подходящих треков).
    """
    if not sounds.get_auto_fill_queue():
        return 0
    if queue.pending_count() > 0:
        # Only stall-prevention: do not top-up while something is already queued.
        # RU: Только анти-простой: не добираем, пока уже что-то в очереди.
        return 0

    tags = sounds.get_auto_fill_tags()
    pool = sounds.list_tracks(tags=tags or None)
    if not pool:
        logger.info(
            "Auto-fill skipped: no tracks%s",
            f" matching tags {tags!r}" if tags else " in library",
        )
        return 0

    # Top up to AUTOFILL_PENDING_TARGET (1), never past the queue cap.
    # RU: Добрать до AUTOFILL_PENDING_TARGET (1), не выше лимита очереди.
    free = min(
        AUTOFILL_PENDING_TARGET - queue.pending_count(),
        queue.max_size - queue.pending_count(),
    )
    if free <= 0:
        return 0

    picker = rng if rng is not None else random
    # Without-replacement sample; shuffle then take free slots (usually 1).
    # RU: Выборка без повторов; shuffle и берём free слотов (обычно 1).
    shuffled = list(pool)
    picker.shuffle(shuffled)
    chosen = shuffled[:free]
    added = queue.enqueue_many(chosen)
    if added:
        logger.info(
            "Auto-filled %d track(s) into empty queue (target=%d, max=%d, tags=%s)",
            len(added),
            AUTOFILL_PENDING_TARGET,
            queue.max_size,
            tags or "all",
        )
    return len(added)


def autofill_settings_snapshot(sounds: SoundManager) -> dict[str, Any]:
    """Compact auto-fill fields for API/tests (subset of get_settings).
    RU: Компактные поля auto-fill для API/тестов (подмножество get_settings).
    """
    return {
        "autoFillQueue": sounds.get_auto_fill_queue(),
        "autoFillTags": sounds.get_auto_fill_tags(),
    }
