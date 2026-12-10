"""In-memory QueueService unit tests."""

from __future__ import annotations

from queue_service import QueueService


def _track(track_id: str = "t1", title: str = "One") -> dict:
    return {
        "id": track_id,
        "nickname": title,
        "filename": f"{track_id}.wav",
        "path": f"/tmp/{track_id}.wav",
        "url": f"/media/{track_id}.wav",
    }


def test_enqueue_and_snapshot(queue_service: QueueService):
    item = queue_service.enqueue(_track())
    snap = queue_service.snapshot()
    assert snap["nowPlaying"] is None
    assert len(snap["queue"]) == 1
    assert snap["queue"][0]["itemId"] == item["itemId"]
    assert snap["queue"][0]["title"] == "One"
    assert snap["queue"][0]["trackId"] == "t1"


def test_remove_and_clear(queue_service: QueueService):
    a = queue_service.enqueue(_track("a", "A"))
    b = queue_service.enqueue(_track("b", "B"))
    assert queue_service.remove(a["itemId"]) is True
    assert [i["trackId"] for i in queue_service.snapshot()["queue"]] == ["b"]
    assert queue_service.remove("missing") is False

    queue_service.clear()
    assert queue_service.snapshot()["queue"] == []
    assert b["itemId"]  # still a valid former id reference


def test_pop_next_sets_now_playing(queue_service: QueueService):
    queue_service.enqueue(_track("a", "A"))
    queue_service.enqueue(_track("b", "B"))

    first = queue_service.pop_next()
    assert first is not None
    assert first["trackId"] == "a"
    snap = queue_service.snapshot()
    assert snap["nowPlaying"]["trackId"] == "a"
    assert [i["trackId"] for i in snap["queue"]] == ["b"]

    second = queue_service.pop_next()
    assert second["trackId"] == "b"
    assert queue_service.snapshot()["nowPlaying"]["trackId"] == "b"

    assert queue_service.pop_next() is None
    assert queue_service.snapshot()["nowPlaying"] is None


def test_clear_can_drop_now_playing(queue_service: QueueService):
    queue_service.enqueue(_track("a", "A"))
    queue_service.pop_next()
    queue_service.enqueue(_track("b", "B"))
    queue_service.clear(clear_now_playing=True)
    snap = queue_service.snapshot()
    assert snap["queue"] == []
    assert snap["nowPlaying"] is None


def test_clear_preserves_now_playing_by_default(queue_service: QueueService):
    queue_service.enqueue(_track("a", "A"))
    queue_service.pop_next()
    queue_service.enqueue(_track("b", "B"))
    queue_service.clear()
    snap = queue_service.snapshot()
    assert snap["queue"] == []
    assert snap["nowPlaying"]["trackId"] == "a"


def test_remove_track_drops_queue_and_now_playing(queue_service: QueueService):
    queue_service.enqueue(_track("a", "A"))
    queue_service.enqueue(_track("b", "B"))
    queue_service.pop_next()  # now playing A, queue has B
    queue_service.remove_track("a")
    snap = queue_service.snapshot()
    assert snap["nowPlaying"] is None
    assert [i["trackId"] for i in snap["queue"]] == ["b"]


def test_clear_now_playing_helper(queue_service: QueueService):
    queue_service.enqueue(_track())
    queue_service.pop_next()
    queue_service.clear_now_playing()
    assert queue_service.snapshot()["nowPlaying"] is None


def test_listener_notified_on_enqueue(queue_service: QueueService):
    calls = []
    queue_service.add_listener(lambda: calls.append(1))
    queue_service.enqueue(_track())
    assert calls == [1]


def test_has_pending(queue_service: QueueService):
    assert queue_service.has_pending() is False
    queue_service.enqueue(_track())
    assert queue_service.has_pending() is True
    queue_service.pop_next()
    assert queue_service.has_pending() is False
