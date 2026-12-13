"""In-memory play queue shared by Flask and the Discord bot.
RU: Очередь воспроизведения в памяти, общая для Flask и Discord-бота.
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable

# Hard cap on *pending* queue length (now-playing does not count).
# Clearer UX: the queue panel count matches the limit; NP is a separate slot.
# RU: Жёсткий лимит длины *ожидающей* очереди (now-playing не считается).
# Понятнее для UX: счётчик панели очереди = лимит; NP — отдельный слот.
DEFAULT_MAX_QUEUE_SIZE = 15

# User-facing reject copy (UI toasts API `error` as-is; product UI is RU).
# EN equivalent: "Queue is full (max 15)".
# RU: Текст отказа для пользователя (тост показывает `error` как есть; UI на RU).
# EN-эквивалент: "Queue is full (max 15)".
QUEUE_FULL_ERROR_RU = f"Очередь заполнена (макс. {DEFAULT_MAX_QUEUE_SIZE})"


class QueueFullError(Exception):
    """Raised when enqueue would exceed the pending-queue size limit.
    RU: Выбрасывается, если enqueue превысил бы лимит длины ожидающей очереди.

    Carries a RU user message (shown in API JSON / UI toast) and max_size.
    RU: Несёт RU-сообщение для пользователя (API JSON / UI toast) и max_size.
    """

    def __init__(self, message: str | None = None, *, max_size: int = DEFAULT_MAX_QUEUE_SIZE) -> None:
        self.max_size = max_size
        self.message = message or f"Очередь заполнена (макс. {max_size})"
        super().__init__(self.message)


class QueueService:
    """Thread-safe FIFO queue with optional now-playing marker and listeners.
    RU: Потокобезопасная FIFO-очередь с маркером now-playing и слушателями.

    Size limit applies to pending items only (``len(queue)``), not nowPlaying.
    Default max is 15; configurable max (≤30) is deferred unless settings land later.
    RU: Лимит — только ожидающие элементы (``len(queue)``), не nowPlaying.
    По умолчанию макс. 15; настраиваемый макс. (≤30) отложен, пока нет settings.
    """

    def __init__(self, *, max_size: int = DEFAULT_MAX_QUEUE_SIZE) -> None:
        """Initialize empty queue state, listener list, and pending-size cap.
        RU: Инициализирует пустую очередь, слушателей и лимит ожидающих.

        ``max_size`` must be >= 1 (tests may use a smaller cap than production 15).
        RU: ``max_size`` должен быть >= 1 (в тестах можно меньший лимит, чем 15).
        """
        if max_size < 1:
            raise ValueError("max_size must be >= 1")
        self._lock = threading.RLock()
        self._items: list[dict[str, Any]] = []
        self._now_playing: dict[str, Any] | None = None
        self._on_change: list[Callable[[], None]] = []
        self._max_size = int(max_size)

    def add_listener(self, callback: Callable[[], None]) -> None:
        """Register a callback invoked after queue mutations.
        RU: Регистрирует колбэк, вызываемый после изменений очереди.
        """
        self._on_change.append(callback)

    def _notify(self) -> None:
        """Notify all listeners; swallow individual callback errors.
        RU: Уведомляет всех слушателей; ошибки отдельных колбэков игнорирует.
        """
        for callback in list(self._on_change):
            try:
                callback()
            except Exception:  # noqa: BLE001
                pass

    def snapshot(self) -> dict[str, Any]:
        """Return a deep-ish copy of nowPlaying + pending queue items.
        RU: Возвращает копию nowPlaying и ожидающих элементов очереди.

        When playback timing is set, nowPlaying also includes live elapsedSec
        (and a top-level progress object) for Discord/queue status polling.
        RU: Если задан тайминг воспроизведения, nowPlaying также содержит живой
        elapsedSec (и top-level progress) для опроса Discord/queue status.
        """
        with self._lock:
            now_playing = (
                self._enrich_now_playing(dict(self._now_playing))
                if self._now_playing
                else None
            )
            return {
                "nowPlaying": now_playing,
                "queue": [dict(item) for item in self._items],
                "progress": self._progress_from_now_playing(now_playing),
                # Pending-only cap (nowPlaying excluded). RU: Лимит только pending.
                "maxSize": self._max_size,
            }

    @staticmethod
    def _enrich_now_playing(item: dict[str, Any]) -> dict[str, Any]:
        """Attach live elapsedSec from startedAt / durationSec when present.
        RU: Добавляет живой elapsedSec из startedAt / durationSec, если они есть.
        """
        started_at = item.get("startedAt")
        if started_at is None:
            return item
        try:
            started = float(started_at)
        except (TypeError, ValueError):
            return item
        elapsed = max(0.0, time.time() - started)
        duration = item.get("durationSec")
        if duration is not None:
            try:
                dur = float(duration)
            except (TypeError, ValueError):
                dur = None
            else:
                if dur == dur and dur > 0:
                    # Clamp so polling cannot show past the end while after() races.
                    # RU: Ограничиваем, чтобы опрос не показывал время после конца при гонке after().
                    elapsed = min(elapsed, dur)
                    item["durationSec"] = dur
        item["elapsedSec"] = elapsed
        item["startedAt"] = started
        return item

    @staticmethod
    def _progress_from_now_playing(now_playing: dict[str, Any] | None) -> dict[str, Any] | None:
        """Build a compact progress payload for API clients that poll status/queue.
        RU: Собирает компактный progress для API-клиентов, опрашивающих status/queue.
        """
        if not now_playing:
            return None
        if "elapsedSec" not in now_playing and now_playing.get("durationSec") is None:
            return None
        return {
            "trackId": now_playing.get("trackId"),
            "title": now_playing.get("title"),
            "elapsedSec": now_playing.get("elapsedSec"),
            "durationSec": now_playing.get("durationSec"),
            "startedAt": now_playing.get("startedAt"),
        }

    def set_now_playing_timing(
        self,
        *,
        duration_sec: float | None,
        started_at: float | None = None,
    ) -> bool:
        """Stamp duration/start on the current nowPlaying item (play-start hook).
        RU: Ставит duration/start на текущий nowPlaying (хук старта воспроизведения).

        Returns False when nothing is playing. started_at defaults to time.time().
        Does not notify listeners — timing is polled via snapshot, not push.
        RU: False, если ничего не играет. started_at по умолчанию — time.time().
        Без notify слушателям — тайминг читается опросом snapshot, не push.
        """
        with self._lock:
            if self._now_playing is None:
                return False
            if started_at is None:
                started_at = time.time()
            try:
                self._now_playing["startedAt"] = float(started_at)
            except (TypeError, ValueError):
                self._now_playing["startedAt"] = time.time()
            if duration_sec is None:
                self._now_playing["durationSec"] = None
            else:
                try:
                    value = float(duration_sec)
                except (TypeError, ValueError):
                    value = None
                else:
                    if value != value or value <= 0:
                        value = None
                self._now_playing["durationSec"] = value
            return True

    @property
    def max_size(self) -> int:
        """Maximum number of pending (not now-playing) queue items.
        RU: Максимум ожидающих элементов очереди (без now-playing).
        """
        return self._max_size

    def pending_count(self) -> int:
        """Return the current pending queue length (excludes now-playing).
        RU: Текущая длина ожидающей очереди (без now-playing).
        """
        with self._lock:
            return len(self._items)

    def is_full(self) -> bool:
        """True when pending length has reached the size cap (enqueue will reject).
        RU: True, если длина pending достигла лимита (enqueue отклонит).
        """
        with self._lock:
            return len(self._items) >= self._max_size

    @staticmethod
    def _item_from_track(track: dict[str, Any]) -> dict[str, Any]:
        """Build a queue/now-playing item snapshot from a library track.
        RU: Собирает снимок элемента очереди/now-playing из трека библиотеки.
        """
        # Snapshot volume so Discord play can apply gain without an extra DB hit;
        # PATCH volume also refreshes matching queue/nowPlaying snapshots.
        # RU: Снимок volume — Discord применяет gain без лишнего чтения БД;
        # PATCH volume также обновляет снимки в очереди/nowPlaying.
        try:
            volume = float(track.get("volume", 1.0))
        except (TypeError, ValueError):
            volume = 1.0
        return {
            "itemId": uuid.uuid4().hex,
            "trackId": track["id"],
            "title": track.get("nickname") or track.get("title") or track["id"],
            "filename": track["filename"],
            "path": track["path"],
            "url": track.get("url"),
            "volume": volume,
        }

    def enqueue(self, track: dict[str, Any]) -> dict[str, Any]:
        """Append a library track as a queue item and notify listeners.
        RU: Добавляет трек библиотеки в очередь и уведомляет слушателей.

        Rejects with QueueFullError when pending length already equals max_size.
        Now-playing does not consume a pending slot (limit is queue list only).
        RU: QueueFullError, если длина pending уже равна max_size.
        Now-playing не занимает слот pending (лимит только список очереди).

        Copies track.volume into the queue item for Discord playback snapshots.
        RU: Копирует track.volume в элемент очереди для снимков Discord playback.
        """
        item = self._item_from_track(track)
        with self._lock:
            # Cap pending only — NP can still play while 15 wait.
            # RU: Лимит только pending — NP может играть при 15 ожидающих.
            if len(self._items) >= self._max_size:
                raise QueueFullError(max_size=self._max_size)
            self._items.append(item)
            payload = dict(item)
        self._notify()
        return payload

    def enqueue_many(self, tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Append many library tracks under one lock; notify once if anything added.
        RU: Добавляет много треков под одним lock; один notify, если что-то добавилось.

        Stops when the pending cap is reached (does not raise QueueFullError).
        Used by batch enqueue so one batch does not spawn N pump wakes.
        RU: Останавливается на лимите pending (без QueueFullError).
        Для пакетного enqueue — один batch без N пробуждений pump.
        """
        if not tracks:
            return []
        added: list[dict[str, Any]] = []
        with self._lock:
            for track in tracks:
                if len(self._items) >= self._max_size:
                    break
                item = self._item_from_track(track)
                self._items.append(item)
                added.append(dict(item))
        if added:
            self._notify()
        return added

    def start_now(self, track: dict[str, Any]) -> dict[str, Any]:
        """Set now-playing from a library track without touching pending (autoplay).
        RU: Ставит now-playing из трека библиотеки, не трогая pending (автовоспроизведение).

        Used when autoplay starts the next track directly after idle/end-of-track
        instead of leaving it in the pending queue (SOU-69).
        RU: Когда автовоспроизведение сразу стартует следующий трек после idle/конца
        трека, а не оставляет его в pending (SOU-69).
        """
        item = self._item_from_track(track)
        with self._lock:
            self._now_playing = dict(item)
        self._notify()
        return dict(item)

    def remove(self, item_id: str) -> bool:
        """Remove one queued item by itemId; return whether anything changed.
        RU: Удаляет один элемент по itemId; возвращает, было ли изменение.
        """
        with self._lock:
            before = len(self._items)
            self._items = [item for item in self._items if item["itemId"] != item_id]
            removed = len(self._items) != before
        if removed:
            self._notify()
        return removed

    def move(self, item_id: str, to_index: int) -> bool:
        """Move one pending queue item to a new 0-based index; notify if order changed.
        RU: Перемещает один ожидающий элемент на новый 0-based индекс; notify при смене порядка.

        Only the pending list is reorderable — now-playing is not an index target.
        Returns False when ``itemId`` is not in the pending queue.
        ``to_index`` is clamped into ``[0, len(queue) - 1]`` after the item is
        removed from its current slot (so callers may pass any int).

        RU: Переупорядочивается только pending — now-playing не целевой индекс.
        False, если ``itemId`` нет в ожидающей очереди.
        ``to_index`` ограничивается ``[0, len(queue) - 1]`` после извлечения
        элемента из текущего слота (вызывающий может передать любой int).
        """
        found, changed = self._relocate(item_id, to_index=to_index)
        if changed:
            self._notify()
        return found

    def move_relative(self, item_id: str, delta: int) -> bool:
        """Move one pending item by a relative step (e.g. -1 up / +1 down).
        RU: Сдвигает один pending-элемент на относительный шаг (напр. -1 вверх / +1 вниз).

        Looks up the current index under the same lock as the relocate so UI
        up/down cannot race with another reorder. Missing itemId → False.
        Boundary steps clamp (already at head + up → no-op, no notify).

        RU: Ищет текущий индекс под тем же lock, что relocate, чтобы UI
        вверх/вниз не гонялся с другой перестановкой. Нет itemId → False.
        Шаги у края clamp'ятся (уже голова + вверх → no-op без notify).
        """
        try:
            step = int(delta)
        except (TypeError, ValueError) as exc:
            raise ValueError("delta must be an integer") from exc
        found, changed = self._relocate(item_id, delta=step)
        if changed:
            self._notify()
        return found

    def _relocate(
        self,
        item_id: str,
        *,
        to_index: int | None = None,
        delta: int | None = None,
    ) -> tuple[bool, bool]:
        """Relocate under lock. Returns (found, changed).
        RU: Переставляет под lock. Возвращает (found, changed).
        """
        with self._lock:
            index = next(
                (i for i, item in enumerate(self._items) if item["itemId"] == item_id),
                None,
            )
            if index is None:
                return False, False
            if delta is not None:
                target: int = index + int(delta)
            else:
                try:
                    target = int(to_index)  # type: ignore[arg-type]
                except (TypeError, ValueError) as exc:
                    raise ValueError("to_index must be an integer") from exc
            item = self._items.pop(index)
            # Clamp after pop so len is the last valid insert position.
            # RU: Clamp после pop — len последний допустимый индекс вставки.
            if target < 0:
                target = 0
            elif target > len(self._items):
                target = len(self._items)
            self._items.insert(target, item)
            return True, target != index

    def clear(self, *, clear_now_playing: bool = False) -> None:
        """Clear pending items; optionally also clear now-playing.
        RU: Очищает ожидающие элементы; опционально также now-playing.
        """
        with self._lock:
            self._items.clear()
            if clear_now_playing:
                self._now_playing = None
        self._notify()

    def remove_track(self, track_id: str) -> None:
        """Drop queued items (and now-playing marker) for a deleted library track.
        RU: Убирает из очереди (и now-playing) элементы удалённого трека библиотеки.
        """
        with self._lock:
            self._items = [item for item in self._items if item["trackId"] != track_id]
            if self._now_playing and self._now_playing.get("trackId") == track_id:
                self._now_playing = None
        self._notify()

    def update_track_title(self, track_id: str, title: str) -> int:
        """Update title snapshots for matching queue/nowPlaying items; return count.
        RU: Обновляет снимки title у совпадающих элементов очереди/nowPlaying; возвращает число.
        """
        title = (title or "").strip() or track_id
        updated = 0
        with self._lock:
            for item in self._items:
                if item.get("trackId") == track_id:
                    item["title"] = title
                    updated += 1
            if self._now_playing and self._now_playing.get("trackId") == track_id:
                self._now_playing["title"] = title
                updated += 1
        if updated:
            self._notify()
        return updated

    def update_track_volume(self, track_id: str, volume: float) -> int:
        """Update volume snapshots for matching queue/nowPlaying items; return count.
        RU: Обновляет снимки volume у совпадающих элементов очереди/nowPlaying; возвращает число.

        Called from PATCH /api/tracks when volume changes; does not alter playback mid-track.
        Invalid values fall back to 1.0 so queue JSON stays numeric.
        RU: Вызывается из PATCH /api/tracks при смене volume; mid-track playback не трогает.
        Некорректные значения → 1.0, чтобы JSON очереди оставался числовым.
        """
        try:
            value = float(volume)
        except (TypeError, ValueError):
            value = 1.0
        updated = 0
        with self._lock:
            for item in self._items:
                if item.get("trackId") == track_id:
                    item["volume"] = value
                    updated += 1
            if self._now_playing and self._now_playing.get("trackId") == track_id:
                self._now_playing["volume"] = value
                updated += 1
        if updated:
            self._notify()
        return updated

    def pop_next(self) -> dict[str, Any] | None:
        """Pop the next item into now-playing, or clear now-playing if empty.
        RU: Достаёт следующий элемент в now-playing или сбрасывает его, если очередь пуста.

        Empty pop notifies only when nowPlaying actually clears (avoids pump storms).
        RU: Пустой pop уведомляет только если nowPlaying реально сбросился (без шторма pump).
        """
        changed = False
        with self._lock:
            if not self._items:
                item = None
                if self._now_playing is not None:
                    self._now_playing = None
                    changed = True
            else:
                item = self._items.pop(0)
                self._now_playing = dict(item)
                changed = True
        if changed:
            self._notify()
        return item

    def set_now_playing(self, item: dict[str, Any] | None) -> None:
        """Explicitly set or clear the now-playing marker.
        RU: Явно задаёт или сбрасывает маркер now-playing.
        """
        with self._lock:
            self._now_playing = dict(item) if item else None
        self._notify()

    def clear_now_playing(self) -> None:
        """Clear only the now-playing marker; no-op notify if already clear.
        RU: Сбрасывает только маркер now-playing; без notify, если уже пусто.
        """
        with self._lock:
            if self._now_playing is None:
                return
            self._now_playing = None
        self._notify()

    def has_pending(self) -> bool:
        """Return True if there are queued items waiting to play.
        RU: True, если в очереди есть ожидающие элементы.
        """
        with self._lock:
            return bool(self._items)
