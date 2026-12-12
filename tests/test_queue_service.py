"""In-memory QueueService unit tests.
RU: Юнит-тесты QueueService в памяти.
"""

from __future__ import annotations

import pytest

from queue_service import (
    DEFAULT_MAX_QUEUE_SIZE,
    QUEUE_FULL_ERROR_RU,
    QueueFullError,
    QueueService,
)


def _track(track_id: str = "t1", title: str = "One", volume: float = 1.0) -> dict:
    """Build a minimal track dict for enqueue helpers.
    RU: Собирает минимальный словарь трека для хелперов enqueue.
    """
    return {
        "id": track_id,
        "nickname": title,
        "filename": f"{track_id}.wav",
        "path": f"/tmp/{track_id}.wav",
        "url": f"/media/{track_id}.wav",
        "volume": volume,
    }


def test_enqueue_and_snapshot(queue_service: QueueService):
    """Enqueue one item and verify snapshot fields.
    RU: Ставит один элемент и проверяет поля snapshot.
    """
    item = queue_service.enqueue(_track())
    snap = queue_service.snapshot()
    assert snap["nowPlaying"] is None
    assert len(snap["queue"]) == 1
    assert snap["queue"][0]["itemId"] == item["itemId"]
    assert snap["queue"][0]["title"] == "One"
    assert snap["queue"][0]["trackId"] == "t1"
    assert snap["queue"][0]["volume"] == 1.0


def test_update_track_volume(queue_service: QueueService):
    """update_track_volume refreshes queued and nowPlaying volume snapshots.
    RU: update_track_volume обновляет снимки volume в очереди и nowPlaying.
    """
    queue_service.enqueue(_track("a", "A", volume=1.0))
    queue_service.enqueue(_track("b", "B", volume=1.0))
    queue_service.set_now_playing(
        {
            "itemId": "np1",
            "trackId": "a",
            "title": "A",
            "filename": "a.wav",
            "path": "/tmp/a.wav",
            "volume": 1.0,
        }
    )
    updated = queue_service.update_track_volume("a", 0.4)
    assert updated == 2
    snap = queue_service.snapshot()
    assert snap["nowPlaying"]["volume"] == pytest.approx(0.4)
    assert snap["queue"][0]["volume"] == pytest.approx(0.4)
    assert snap["queue"][1]["volume"] == 1.0


def test_remove_and_clear(queue_service: QueueService):
    """Remove by itemId and clear remaining pending items.
    RU: Удаляет по itemId и очищает оставшиеся ожидающие элементы.
    """
    a = queue_service.enqueue(_track("a", "A"))
    b = queue_service.enqueue(_track("b", "B"))
    assert queue_service.remove(a["itemId"]) is True
    assert [i["trackId"] for i in queue_service.snapshot()["queue"]] == ["b"]
    assert queue_service.remove("missing") is False

    queue_service.clear()
    assert queue_service.snapshot()["queue"] == []
    assert b["itemId"]  # still a valid former id reference


def test_move_reorders_pending_queue(queue_service: QueueService):
    """move() relocates a pending item by 0-based index and notifies on change.
    RU: move() переставляет pending-элемент по 0-based индексу и notify при смене.

    Now-playing is untouched; missing itemId → False; same/clamp no-op skips notify.
    RU: Now-playing не трогается; нет itemId → False; same/clamp no-op без notify.
    """
    a = queue_service.enqueue(_track("a", "A"))
    b = queue_service.enqueue(_track("b", "B"))
    c = queue_service.enqueue(_track("c", "C"))
    calls: list[int] = []
    queue_service.add_listener(lambda: calls.append(1))

    assert queue_service.move(a["itemId"], 2) is True
    assert [i["trackId"] for i in queue_service.snapshot()["queue"]] == ["b", "c", "a"]
    assert calls == [1]

    assert queue_service.move(c["itemId"], 0) is True
    assert [i["trackId"] for i in queue_service.snapshot()["queue"]] == ["c", "b", "a"]
    assert calls == [1, 1]

    # Idempotent same index: still True, no extra notify.
    # RU: Идемпотентный тот же индекс: всё ещё True, без лишнего notify.
    before = len(calls)
    assert queue_service.move(c["itemId"], 0) is True
    assert len(calls) == before
    assert [i["trackId"] for i in queue_service.snapshot()["queue"]] == ["c", "b", "a"]

    # Out-of-range clamps to ends without error.
    # RU: За пределами clamp к краям без ошибки.
    assert queue_service.move(a["itemId"], 99) is True
    assert [i["trackId"] for i in queue_service.snapshot()["queue"]] == ["c", "b", "a"]
    assert queue_service.move(a["itemId"], -5) is True
    assert [i["trackId"] for i in queue_service.snapshot()["queue"]] == ["a", "c", "b"]

    assert queue_service.move("missing", 0) is False

    # Pending reorder must not disturb nowPlaying.
    # RU: Перестановка pending не должна трогать nowPlaying.
    queue_service.pop_next()  # now playing A; pending C, B
    np_before = queue_service.snapshot()["nowPlaying"]["trackId"]
    head = queue_service.snapshot()["queue"][0]
    assert queue_service.move(head["itemId"], 1) is True
    snap = queue_service.snapshot()
    assert snap["nowPlaying"]["trackId"] == np_before
    assert [i["trackId"] for i in snap["queue"]] == ["b", "c"]


def test_move_relative_up_down(queue_service: QueueService):
    """move_relative(-1/+1) implements UI up/down under one lock.
    RU: move_relative(-1/+1) реализует UI вверх/вниз под одним lock.

    Boundary steps are successful no-ops (no notify); missing id → False.
    RU: Шаги у края — успешный no-op (без notify); нет id → False.
    """
    a = queue_service.enqueue(_track("a", "A"))
    b = queue_service.enqueue(_track("b", "B"))
    c = queue_service.enqueue(_track("c", "C"))
    calls: list[int] = []
    queue_service.add_listener(lambda: calls.append(1))

    assert queue_service.move_relative(b["itemId"], -1) is True  # up
    assert [i["trackId"] for i in queue_service.snapshot()["queue"]] == ["b", "a", "c"]
    assert calls == [1]

    assert queue_service.move_relative(b["itemId"], 1) is True  # down
    assert [i["trackId"] for i in queue_service.snapshot()["queue"]] == ["a", "b", "c"]
    assert calls == [1, 1]

    before = len(calls)
    assert queue_service.move_relative(a["itemId"], -1) is True  # already head
    assert len(calls) == before
    assert [i["trackId"] for i in queue_service.snapshot()["queue"]] == ["a", "b", "c"]

    assert queue_service.move_relative(c["itemId"], 1) is True  # already tail
    assert len(calls) == before
    assert queue_service.move_relative("missing", 1) is False


def test_pop_next_sets_now_playing(queue_service: QueueService):
    """pop_next promotes the head item into nowPlaying.
    RU: pop_next переносит головной элемент в nowPlaying.
    """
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
    """clear(clear_now_playing=True) wipes both queue and nowPlaying.
    RU: clear(clear_now_playing=True) очищает и очередь, и nowPlaying.
    """
    queue_service.enqueue(_track("a", "A"))
    queue_service.pop_next()
    queue_service.enqueue(_track("b", "B"))
    queue_service.clear(clear_now_playing=True)
    snap = queue_service.snapshot()
    assert snap["queue"] == []
    assert snap["nowPlaying"] is None


def test_clear_preserves_now_playing_by_default(queue_service: QueueService):
    """Default clear keeps nowPlaying while dropping pending items.
    RU: clear по умолчанию сохраняет nowPlaying и сбрасывает ожидающие элементы.
    """
    queue_service.enqueue(_track("a", "A"))
    queue_service.pop_next()
    queue_service.enqueue(_track("b", "B"))
    queue_service.clear()
    snap = queue_service.snapshot()
    assert snap["queue"] == []
    assert snap["nowPlaying"]["trackId"] == "a"


def test_remove_track_drops_queue_and_now_playing(queue_service: QueueService):
    """remove_track drops matching nowPlaying and queued items.
    RU: remove_track убирает совпадающие nowPlaying и элементы очереди.
    """
    queue_service.enqueue(_track("a", "A"))
    queue_service.enqueue(_track("b", "B"))
    queue_service.pop_next()  # now playing A, queue has B
    queue_service.remove_track("a")
    snap = queue_service.snapshot()
    assert snap["nowPlaying"] is None
    assert [i["trackId"] for i in snap["queue"]] == ["b"]


def test_update_track_title_updates_queue_and_now_playing(queue_service: QueueService):
    """Bug 3 unit: update_track_title refreshes matching queue and nowPlaying title snapshots.
    RU: Юнит бага 3: update_track_title обновляет снимки title в очереди и nowPlaying.
    """
    queue_service.enqueue(_track("a", "OldA"))
    queue_service.enqueue(_track("b", "OldB"))
    queue_service.pop_next()  # now playing A
    queue_service.enqueue(_track("a", "OldA-again"))

    count = queue_service.update_track_title("a", "NewA")
    assert count == 2
    snap = queue_service.snapshot()
    assert snap["nowPlaying"]["title"] == "NewA"
    assert snap["queue"][0]["title"] == "OldB"
    assert snap["queue"][1]["title"] == "NewA"

    assert queue_service.update_track_title("missing", "Nope") == 0


def test_clear_now_playing_helper(queue_service: QueueService):
    """clear_now_playing only clears the current marker.
    RU: clear_now_playing сбрасывает только текущий маркер.
    """
    queue_service.enqueue(_track())
    queue_service.pop_next()
    queue_service.clear_now_playing()
    assert queue_service.snapshot()["nowPlaying"] is None


def test_now_playing_timing_exposes_elapsed_and_progress(queue_service: QueueService, monkeypatch):
    """set_now_playing_timing stamps duration; snapshot adds elapsedSec + progress.
    RU: set_now_playing_timing ставит duration; snapshot добавляет elapsedSec + progress.
    """
    queue_service.enqueue(_track(track_id="t-dur", title="Timed"))
    queue_service.pop_next()
    # Idle nowPlaying (pre-play) has no progress payload yet.
    # RU: Idle nowPlaying (до play) ещё без progress.
    assert queue_service.snapshot()["progress"] is None

    fixed_now = 1_700_000_100.0
    monkeypatch.setattr("queue_service.time.time", lambda: fixed_now)
    assert queue_service.set_now_playing_timing(
        duration_sec=120.0,
        started_at=fixed_now - 42.5,
    )
    snap = queue_service.snapshot()
    np = snap["nowPlaying"]
    assert np["trackId"] == "t-dur"
    assert np["durationSec"] == 120.0
    assert np["startedAt"] == fixed_now - 42.5
    assert np["elapsedSec"] == pytest.approx(42.5)
    assert snap["progress"] == {
        "trackId": "t-dur",
        "title": "Timed",
        "elapsedSec": pytest.approx(42.5),
        "durationSec": 120.0,
        "startedAt": fixed_now - 42.5,
    }

    # Elapsed clamps to duration so late polls cannot overshoot.
    # RU: Elapsed ограничивается duration, чтобы поздний опрос не ушёл за конец.
    monkeypatch.setattr("queue_service.time.time", lambda: fixed_now + 500)
    assert queue_service.snapshot()["nowPlaying"]["elapsedSec"] == 120.0


def test_set_now_playing_timing_noop_when_idle(queue_service: QueueService):
    """Timing stamp returns False when nothing is now-playing.
    RU: Штамп тайминга возвращает False, если сейчас ничего не играет.
    """
    assert queue_service.set_now_playing_timing(duration_sec=10.0) is False
    assert queue_service.snapshot()["progress"] is None


def test_clear_now_playing_skips_notify_when_already_clear(queue_service: QueueService):
    """Redundant clear_now_playing must not notify (avoids pump Task storms).
    RU: Лишний clear_now_playing не должен notify (без шторма pump Task).
    """
    calls: list[int] = []
    queue_service.add_listener(lambda: calls.append(1))
    queue_service.clear_now_playing()
    queue_service.clear_now_playing()
    assert calls == []


def test_empty_pop_next_skips_notify_when_already_idle(queue_service: QueueService):
    """Empty pop_next with no nowPlaying must not notify.
    RU: Пустой pop_next без nowPlaying не должен notify.
    """
    calls: list[int] = []
    queue_service.add_listener(lambda: calls.append(1))
    assert queue_service.pop_next() is None
    assert queue_service.pop_next() is None
    assert calls == []


def test_listener_notified_on_enqueue(queue_service: QueueService):
    """Listeners are notified after enqueue.
    RU: Слушатели уведомляются после enqueue.
    """
    calls = []
    queue_service.add_listener(lambda: calls.append(1))
    queue_service.enqueue(_track())
    assert calls == [1]


def test_has_pending(queue_service: QueueService):
    """has_pending reflects whether queued items remain.
    RU: has_pending отражает наличие ожидающих элементов.
    """
    assert queue_service.has_pending() is False
    queue_service.enqueue(_track())
    assert queue_service.has_pending() is True
    queue_service.pop_next()
    assert queue_service.has_pending() is False


def test_enqueue_rejects_when_pending_full():
    """Pending-only cap: 15th enqueue ok, 16th raises QueueFullError; NP ignored.
    RU: Лимит только pending: 15-й enqueue ок, 16-й — QueueFullError; NP не считается.

    Uses a tiny max_size=2 for speed while asserting DEFAULT_MAX_QUEUE_SIZE == 15
    and the RU reject copy used by the API/UI toast.
    RU: Для скорости max_size=2, но проверяем DEFAULT_MAX_QUEUE_SIZE == 15
    и RU-текст отказа для API/UI toast.
    """
    assert DEFAULT_MAX_QUEUE_SIZE == 15
    assert "15" in QUEUE_FULL_ERROR_RU
    assert "Очередь заполнена" in QUEUE_FULL_ERROR_RU

    q = QueueService(max_size=2)
    assert q.max_size == 2
    assert q.snapshot()["maxSize"] == 2
    assert q.is_full() is False

    q.enqueue(_track("a", "A"))
    q.enqueue(_track("b", "B"))
    assert q.pending_count() == 2
    assert q.is_full() is True

    with pytest.raises(QueueFullError) as raised:
        q.enqueue(_track("c", "C"))
    assert raised.value.max_size == 2
    assert raised.value.message == "Очередь заполнена (макс. 2)"
    assert q.pending_count() == 2
    assert [i["trackId"] for i in q.snapshot()["queue"]] == ["a", "b"]

    # Now-playing does not free or consume a pending slot for the cap.
    # RU: Now-playing не освобождает и не занимает слот pending для лимита.
    q.set_now_playing(
        {
            "itemId": "np1",
            "trackId": "np",
            "title": "Playing",
            "filename": "np.wav",
            "path": "/tmp/np.wav",
            "volume": 1.0,
        }
    )
    with pytest.raises(QueueFullError):
        q.enqueue(_track("d", "D"))

    # Removing one pending item frees a slot even while NP is set.
    # RU: Удаление одного pending освобождает слот даже при установленном NP.
    head_id = q.snapshot()["queue"][0]["itemId"]
    assert q.remove(head_id) is True
    assert q.is_full() is False
    q.enqueue(_track("e", "E"))
    assert q.pending_count() == 2
    assert q.snapshot()["nowPlaying"]["trackId"] == "np"


def test_enqueue_default_cap_fifteen(queue_service: QueueService):
    """Production default allows exactly 15 pending items then rejects.
    RU: Прод-дефолт допускает ровно 15 pending, затем отклоняет.
    """
    assert queue_service.max_size == DEFAULT_MAX_QUEUE_SIZE
    for i in range(DEFAULT_MAX_QUEUE_SIZE):
        queue_service.enqueue(_track(f"t{i}", f"T{i}"))
    assert queue_service.pending_count() == DEFAULT_MAX_QUEUE_SIZE
    with pytest.raises(QueueFullError) as raised:
        queue_service.enqueue(_track("overflow", "Overflow"))
    assert raised.value.message == QUEUE_FULL_ERROR_RU
    assert raised.value.max_size == 15


def test_max_size_must_be_positive():
    """Constructor rejects max_size < 1.
    RU: Конструктор отклоняет max_size < 1.
    """
    with pytest.raises(ValueError):
        QueueService(max_size=0)
