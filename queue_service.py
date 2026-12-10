"""In-memory play queue shared by Flask and the Discord bot."""

from __future__ import annotations

import threading
import uuid
from typing import Any, Callable


class QueueService:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._items: list[dict[str, Any]] = []
        self._now_playing: dict[str, Any] | None = None
        self._on_change: list[Callable[[], None]] = []

    def add_listener(self, callback: Callable[[], None]) -> None:
        self._on_change.append(callback)

    def _notify(self) -> None:
        for callback in list(self._on_change):
            try:
                callback()
            except Exception:  # noqa: BLE001
                pass

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "nowPlaying": dict(self._now_playing) if self._now_playing else None,
                "queue": [dict(item) for item in self._items],
            }

    def enqueue(self, track: dict[str, Any]) -> dict[str, Any]:
        item = {
            "itemId": uuid.uuid4().hex,
            "trackId": track["id"],
            "title": track.get("nickname") or track.get("title") or track["id"],
            "filename": track["filename"],
            "path": track["path"],
            "url": track.get("url"),
        }
        with self._lock:
            self._items.append(item)
            payload = dict(item)
        self._notify()
        return payload

    def remove(self, item_id: str) -> bool:
        with self._lock:
            before = len(self._items)
            self._items = [item for item in self._items if item["itemId"] != item_id]
            removed = len(self._items) != before
        if removed:
            self._notify()
        return removed

    def clear(self, *, clear_now_playing: bool = False) -> None:
        with self._lock:
            self._items.clear()
            if clear_now_playing:
                self._now_playing = None
        self._notify()

    def remove_track(self, track_id: str) -> None:
        """Drop queued items (and now-playing marker) for a deleted library track."""
        with self._lock:
            self._items = [item for item in self._items if item["trackId"] != track_id]
            if self._now_playing and self._now_playing.get("trackId") == track_id:
                self._now_playing = None
        self._notify()

    def pop_next(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._items:
                self._now_playing = None
                item = None
            else:
                item = self._items.pop(0)
                self._now_playing = dict(item)
        self._notify()
        return item

    def set_now_playing(self, item: dict[str, Any] | None) -> None:
        with self._lock:
            self._now_playing = dict(item) if item else None
        self._notify()

    def clear_now_playing(self) -> None:
        with self._lock:
            self._now_playing = None
        self._notify()

    def has_pending(self) -> bool:
        with self._lock:
            return bool(self._items)
