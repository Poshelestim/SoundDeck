"""In-memory play queue shared by Flask and the Discord bot.
RU: Очередь воспроизведения в памяти, общая для Flask и Discord-бота.
"""

from __future__ import annotations

import threading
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
        """
        with self._lock:
            return {
                "nowPlaying": dict(self._now_playing) if self._now_playing else None,
                "queue": [dict(item) for item in self._items],
            }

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
