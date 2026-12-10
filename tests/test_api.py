"""Flask API tests via test client (no Discord token).
RU: Тесты Flask API через test client (без Discord-токена).
"""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.helpers import make_wav_bytes


def _upload(client, filename: str = "tone.wav", nickname: str | None = "Tone", tags: str = ""):
    """POST a multipart track upload to /api/tracks.
    RU: POST multipart-загрузки трека на /api/tracks.
    """
    data = {
        "file": (io.BytesIO(make_wav_bytes()), filename),
    }
    if nickname is not None:
        data["nickname"] = nickname
    if tags:
        data["tags"] = tags
    return client.post(
        "/api/tracks",
        data=data,
        content_type="multipart/form-data",
    )


def test_index_ok(flask_client):
    """Index page loads and uses askText modal instead of window.prompt.
    RU: Главная страница открывается и использует модал askText вместо window.prompt.
    """
    res = flask_client.get("/")
    assert res.status_code == 200
    assert b"SoundDeck" in res.data
    # Rename/Tags must use in-page askText modal — window.prompt is often blocked.
    # RU: Rename/Tags должны использовать askText — window.prompt часто блокируется.
    html = res.data.decode("utf-8")
    assert "function askText" in html
    assert 'id="text-modal"' in html
    assert 'prompt("Новый никнейм"' not in html
    assert 'prompt("Теги через запятую"' not in html


def test_tracks_crud_and_media(flask_client):
    """Exercise track create/list/media/rename/tags/delete via the HTTP API.
    RU: Проверяет create/list/media/rename/tags/delete треков через HTTP API.
    """
    empty = flask_client.get("/api/tracks")
    assert empty.status_code == 200
    assert empty.get_json()["tracks"] == []

    created = _upload(flask_client, nickname="Alpha", tags="one, two")
    assert created.status_code == 201
    body = created.get_json()
    assert body["ok"] is True
    track = body["track"]
    assert track["nickname"] == "Alpha"
    assert track["tags"] == ["one", "two"]
    track_id = track["id"]

    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert len(listed) == 1

    media = flask_client.get(track["url"])
    assert media.status_code == 200
    assert len(media.data) > 0
    media.close()

    renamed = flask_client.patch(
        f"/api/tracks/{track_id}",
        json={"nickname": "Beta"},
    )
    assert renamed.status_code == 200
    assert renamed.get_json()["track"]["nickname"] == "Beta"
    assert renamed.get_json()["track"]["id"] == track_id
    assert renamed.get_json()["track"]["filename"] == track["filename"]
    assert renamed.get_json()["track"]["tags"] == ["one", "two"]

    tagged = flask_client.patch(
        f"/api/tracks/{track_id}",
        json={"tags": ["sfx", "meme"]},
    )
    assert tagged.status_code == 200
    assert tagged.get_json()["track"]["tags"] == ["sfx", "meme"]
    assert tagged.get_json()["track"]["nickname"] == "Beta"

    both = flask_client.patch(
        f"/api/tracks/{track_id}",
        json={"nickname": "Gamma", "tags": "intro, outro"},
    )
    assert both.status_code == 200
    assert both.get_json()["track"]["nickname"] == "Gamma"
    assert both.get_json()["track"]["tags"] == ["intro", "outro"]

    cleared = flask_client.patch(
        f"/api/tracks/{track_id}",
        json={"tags": []},
    )
    assert cleared.status_code == 200
    assert cleared.get_json()["track"]["tags"] == []

    missing_fields = flask_client.patch(f"/api/tracks/{track_id}", json={})
    assert missing_fields.status_code == 400

    deleted = flask_client.delete(f"/api/tracks/{track_id}")
    assert deleted.status_code == 200
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []


def test_upload_and_update_tags(flask_client):
    """Upload with comma tags and PATCH normalized tag lists.
    RU: Загрузка с тегами через запятую и PATCH нормализованных списков тегов.
    """
    created = _upload(flask_client, nickname="Tagged", tags=" a , b,,c ")
    assert created.status_code == 201
    track = created.get_json()["track"]
    assert track["tags"] == ["a", "b", "c"]

    updated = flask_client.patch(
        f"/api/tracks/{track['id']}",
        json={"tags": ["x", " y ", "", "z"]},
    )
    assert updated.status_code == 200
    assert updated.get_json()["track"]["tags"] == ["x", "y", "z"]

    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert listed[0]["tags"] == ["x", "y", "z"]


def test_queue_endpoints(flask_client):
    """Cover enqueue/list/remove/clear queue HTTP endpoints.
    RU: Покрывает HTTP-эндпоинты enqueue/list/remove/clear очереди.
    """
    track = _upload(flask_client).get_json()["track"]

    missing = flask_client.post("/api/queue", json={})
    assert missing.status_code == 400

    enq = flask_client.post("/api/queue", json={"trackId": track["id"]})
    assert enq.status_code == 201
    item_id = enq.get_json()["item"]["itemId"]
    assert len(enq.get_json()["queue"]) == 1

    q = flask_client.get("/api/queue").get_json()
    assert q["nowPlaying"] is None
    assert q["queue"][0]["itemId"] == item_id

    removed = flask_client.delete(f"/api/queue/{item_id}")
    assert removed.status_code == 200
    assert removed.get_json()["queue"] == []

    flask_client.post("/api/queue", json={"trackId": track["id"]})
    cleared = flask_client.post("/api/queue/clear")
    assert cleared.status_code == 200
    assert cleared.get_json()["queue"] == []


def test_delete_track_removes_from_queue(flask_client):
    """Deleting a library track also removes it from the play queue.
    RU: Удаление трека библиотеки также убирает его из очереди воспроизведения.
    """
    track = _upload(flask_client).get_json()["track"]
    flask_client.post("/api/queue", json={"trackId": track["id"]})
    flask_client.delete(f"/api/tracks/{track['id']}")
    assert flask_client.get("/api/queue").get_json()["queue"] == []


def test_delete_non_current_track_does_not_skip(flask_client, monkeypatch):
    """Deleting a non-current track must not abort unrelated Discord playback.
    RU: Удаление не-текущего трека не должно прерывать чужое воспроизведение Discord.
    """
    import app as app_module

    current = _upload(flask_client, nickname="Current").get_json()["track"]
    other = _upload(flask_client, nickname="Other").get_json()["track"]
    app_module.queue.set_now_playing(
        {
            "itemId": "np1",
            "trackId": current["id"],
            "title": current["nickname"],
            "filename": current["filename"],
            "path": current["path"],
        }
    )
    skip = MagicMock(return_value={"ok": True})
    monkeypatch.setattr(app_module.bot, "skip", skip)
    monkeypatch.setattr(
        app_module.bot,
        "status",
        MagicMock(
            return_value={
                "connected": True,
                "playing": True,
                "paused": False,
            }
        ),
    )

    res = flask_client.delete(f"/api/tracks/{other['id']}")
    assert res.status_code == 200
    assert skip.call_count == 0
    assert app_module.queue.snapshot()["nowPlaying"]["trackId"] == current["id"]


def test_delete_current_playing_track_skips(flask_client, monkeypatch):
    """Deleting the currently playing track should call bot.skip().
    RU: Удаление текущего играющего трека должно вызывать bot.skip().
    """
    import app as app_module

    track = _upload(flask_client, nickname="Playing").get_json()["track"]
    app_module.queue.set_now_playing(
        {
            "itemId": "np1",
            "trackId": track["id"],
            "title": track["nickname"],
            "filename": track["filename"],
            "path": track["path"],
        }
    )
    skip = MagicMock(return_value={"ok": True})
    monkeypatch.setattr(app_module.bot, "skip", skip)
    monkeypatch.setattr(
        app_module.bot,
        "status",
        MagicMock(
            return_value={
                "connected": True,
                "playing": True,
                "paused": False,
            }
        ),
    )

    res = flask_client.delete(f"/api/tracks/{track['id']}")
    assert res.status_code == 200
    assert skip.call_count == 1
    assert app_module.queue.snapshot()["nowPlaying"] is None


def test_delete_current_paused_track_skips(flask_client, monkeypatch):
    """Deleting the current paused track should also call bot.skip()/stop path.
    RU: Удаление текущего трека на паузе тоже должно вызвать bot.skip().
    """
    import app as app_module

    track = _upload(flask_client, nickname="Paused").get_json()["track"]
    app_module.queue.set_now_playing(
        {
            "itemId": "np1",
            "trackId": track["id"],
            "title": track["nickname"],
            "filename": track["filename"],
            "path": track["path"],
        }
    )
    skip = MagicMock(return_value={"ok": True})
    monkeypatch.setattr(app_module.bot, "skip", skip)
    monkeypatch.setattr(
        app_module.bot,
        "status",
        MagicMock(
            return_value={
                "connected": True,
                "playing": False,
                "paused": True,
            }
        ),
    )

    res = flask_client.delete(f"/api/tracks/{track['id']}")
    assert res.status_code == 200
    assert skip.call_count == 1
    assert app_module.queue.snapshot()["nowPlaying"] is None


def test_delete_unlink_failure_keeps_track_in_library(flask_client, monkeypatch):
    """API delete must not drop the library row when unlink fails with PermissionError.
    RU: API delete не должен убирать строку библиотеки, если unlink падает с PermissionError.
    """
    track = _upload(flask_client, nickname="Locked").get_json()["track"]
    track_id = track["id"]

    def _locked_unlink(self, *args, **kwargs):
        """Simulate a locked audio file during API delete.
        RU: Симулирует заблокированный аудиофайл во время API delete.
        """
        raise PermissionError("file in use")

    monkeypatch.setattr(Path, "unlink", _locked_unlink)
    monkeypatch.setattr("time.sleep", lambda _s: None)

    # Flask TESTING re-raises; assert failure leaves library consistent.
    # RU: Flask TESTING пробрасывает исключение; проверяем согласованность библиотеки.
    with pytest.raises(PermissionError):
        flask_client.delete(f"/api/tracks/{track_id}")

    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert any(t["id"] == track_id for t in listed)
    assert Path(track["path"]).exists()


def test_discord_status_without_token(flask_client):
    """Discord status reports disabled when no token is configured.
    RU: Статус Discord показывает disabled без настроенного токена.
    """
    res = flask_client.get("/api/discord/status")
    assert res.status_code == 200
    data = res.get_json()
    assert data["ok"] is True
    assert data["discord"]["enabled"] is False
    assert data["discord"]["connected"] is False
    assert data["discord"]["ready"] is False


def test_discord_guilds_empty_without_token(flask_client):
    """Guild list is empty when the bot is disabled.
    RU: Список серверов пуст, когда бот выключен.
    """
    res = flask_client.get("/api/discord/guilds")
    assert res.status_code == 200
    assert res.get_json()["guilds"] == []


def test_discord_join_without_token(flask_client):
    """Join fails with a clear error when DISCORD_TOKEN is missing.
    RU: Join падает с понятной ошибкой, если нет DISCORD_TOKEN.
    """
    res = flask_client.post(
        "/api/discord/join",
        json={"guildId": "1", "channelId": "2"},
    )
    assert res.status_code == 400
    assert "DISCORD_TOKEN" in res.get_json()["error"]


def test_queue_skip_stop_without_token(flask_client):
    """Skip/stop return 400 when Discord bot is disabled.
    RU: Skip/stop возвращают 400, когда Discord-бот выключен.
    """
    skip = flask_client.post("/api/queue/skip")
    assert skip.status_code == 400
    stop = flask_client.post("/api/queue/stop")
    assert stop.status_code == 400


def test_leave_without_token_ok(flask_client):
    """Leave short-circuits cleanly when the bot is disabled / has no loop.
    RU: Leave корректно завершается, когда бот выключен / нет loop.
    """
    # leave() short-circuits when bot disabled / no loop.
    # RU: leave() коротко замыкается без бота / без loop.
    res = flask_client.post("/api/discord/leave")
    assert res.status_code == 200
    assert res.get_json()["discord"]["enabled"] is False
