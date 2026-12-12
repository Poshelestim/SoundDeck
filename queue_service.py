"""In-memory play queue shared by Flask and the Discord bot.
RU: Очередь воспроизведения в памяти, общая для Flask и Discord-бота.
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable


class QueueService:
    """Thread-safe FIFO queue with optional now-playing marker and listeners.
    RU: Потокобезопасная FIFO-очередь с маркером now-playing и слушателями.
    """

    def __init__(self) -> None:
        """Initialize empty queue state and listener list.
        RU: Инициализирует пустое состояние очереди и список слушателей.
        """
        self._lock = threading.RLock()
        self._items: list[dict[str, Any]] = []
        self._now_playing: dict[str, Any] | None = None
        self._on_change: list[Callable[[], None]] = []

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

    def enqueue(self, track: dict[str, Any]) -> dict[str, Any]:
        """Append a library track as a queue item and notify listeners.
        RU: Добавляет трек библиотеки в очередь и уведомляет слушателей.

        Copies track.volume into the queue item for Discord playback snapshots.
        RU: Копирует track.volume в элемент очереди для снимков Discord playback.
        """
        # Snapshot volume so Discord play can apply gain without an extra DB hit;
        # PATCH volume also refreshes matching queue/nowPlaying snapshots.
        # RU: Снимок volume — Discord применяет gain без лишнего чтения БД;
        # PATCH volume также обновляет снимки в очереди/nowPlaying.
        try:
            volume = float(track.get("volume", 1.0))
        except (TypeError, ValueError):
            volume = 1.0
        item = {
            "itemId": uuid.uuid4().hex,
            "trackId": track["id"],
            "title": track.get("nickname") or track.get("title") or track["id"],
            "filename": track["filename"],
            "path": track["path"],
            "url": track.get("url"),
            "volume": volume,
        }
        with self._lock:
            self._items.append(item)
            payload = dict(item)
        self._notify()
        return payload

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
