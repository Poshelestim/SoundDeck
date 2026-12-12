"""Tests for rotating backgrounds list/serve API (jpg/png/webp/gif).
RU: Тесты API списка/отдачи вращающихся фонов (jpg/png/webp/gif).
"""

from __future__ import annotations

from pathlib import Path

import pytest

import app as app_module


# Tiny JPEG-ish payload for serve/list tests (bytes identity only).
# RU: Крошечный JPEG-подобный payload для тестов list/serve (сверка байтов).
_MIN_JPEG = bytes(
    [
        0xFF,
        0xD8,
        0xFF,
        0xE0,
        0x00,
        0x10,
        0x4A,
        0x46,
        0x49,
        0x46,
        0x00,
        0x01,
        0x01,
        0x00,
        0x00,
        0x01,
        0x00,
        0x01,
        0x00,
        0x00,
        0xFF,
        0xD9,
    ]
)
# Minimal PNG / WebP / GIF-ish payloads (extension + Content-Type checks).
# RU: Минимальные PNG / WebP / GIF-подобные payload (проверка расширения + Content-Type).
_MIN_PNG = b"\x89PNG\r\n\x1a\n"
_MIN_WEBP = b"RIFF\x08\x00\x00\x00WEBP"
_MIN_GIF = b"GIF89a"


def test_list_backgrounds_empty(flask_client):
    """Empty backgrounds folder returns ok + empty list (no error).
    RU: Пустая папка фонов → ok + пустой список (без ошибки).
    """
    res = flask_client.get("/api/backgrounds")
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    assert body["backgrounds"] == []


def test_list_backgrounds_missing_dir(tmp_path):
    """Missing backgrounds directory still returns empty list.
    RU: Отсутствующая папка фонов всё равно даёт пустой список.
    """
    upload_dir = tmp_path / "uploads"
    db_path = tmp_path / "sounddeck.db"
    missing = tmp_path / "no-such-backgrounds"
    upload_dir.mkdir()
    assert not missing.exists()

    flask_app = app_module.create_app(
        upload_dir=upload_dir,
        db_path=db_path,
        backgrounds_dir=missing,
        start_bot=False,
    )
    # create_app mkdir's the path; remove it to simulate a deleted folder.
    # RU: create_app создаёт путь; удаляем, чтобы имитировать удалённую папку.
    missing.rmdir()
    client = flask_app.test_client()
    res = client.get("/api/backgrounds")
    assert res.status_code == 200
    assert res.get_json()["backgrounds"] == []


def test_list_and_serve_jpg_png_webp_gif(flask_client, tmp_library):
    """List/serve .jpg/.jpeg/.png/.webp/.gif; ignore txt; correct MIME + bytes.
    RU: Список/отдача .jpg/.jpeg/.png/.webp/.gif; txt игнор; верный MIME + байты.
    """
    _upload_dir, _db_path, backgrounds_dir = tmp_library
    (backgrounds_dir / "zeta.jpg").write_bytes(_MIN_JPEG)
    (backgrounds_dir / "Alpha.JPEG").write_bytes(_MIN_JPEG)
    (backgrounds_dir / "banner.png").write_bytes(_MIN_PNG)
    (backgrounds_dir / "art.WEBP").write_bytes(_MIN_WEBP)
    (backgrounds_dir / "loop.GIF").write_bytes(_MIN_GIF)
    (backgrounds_dir / "notes.txt").write_text("not an image", encoding="utf-8")
    (backgrounds_dir / "nested").mkdir()
    (backgrounds_dir / "nested" / "deep.jpg").write_bytes(_MIN_JPEG)

    listed = flask_client.get("/api/backgrounds")
    assert listed.status_code == 200
    body = listed.get_json()
    assert body["ok"] is True
    names = [item["name"] for item in body["backgrounds"]]
    # Case-insensitive sort; only top-level allowed image files.
    # RU: Сортировка без учёта регистра; только разрешённые картинки на верхнем уровне.
    assert names == ["Alpha.JPEG", "art.WEBP", "banner.png", "loop.GIF", "zeta.jpg"]
    assert all(item["url"] == f"/backgrounds/{item['name']}" for item in body["backgrounds"])

    served = flask_client.get("/backgrounds/zeta.jpg")
    assert served.status_code == 200
    assert served.data == _MIN_JPEG
    assert "image/jpeg" in (served.content_type or "")
    served.close()

    upper = flask_client.get("/backgrounds/Alpha.JPEG")
    assert upper.status_code == 200
    assert upper.data == _MIN_JPEG
    assert "image/jpeg" in (upper.content_type or "")
    upper.close()

    png = flask_client.get("/backgrounds/banner.png")
    assert png.status_code == 200
    assert png.data == _MIN_PNG
    assert "image/png" in (png.content_type or "")
    png.close()

    webp = flask_client.get("/backgrounds/art.WEBP")
    assert webp.status_code == 200
    assert webp.data == _MIN_WEBP
    assert "image/webp" in (webp.content_type or "")
    webp.close()

    gif = flask_client.get("/backgrounds/loop.GIF")
    assert gif.status_code == 200
    assert gif.data == _MIN_GIF
    assert "image/gif" in (gif.content_type or "")
    gif.close()

    # Unsupported under /backgrounds is rejected even if the file exists.
    # RU: Неподдерживаемое под /backgrounds отклоняется, даже если файл есть.
    txt = flask_client.get("/backgrounds/notes.txt")
    assert txt.status_code == 404

    missing = flask_client.get("/backgrounds/nope.jpg")
    assert missing.status_code == 404


def test_list_background_files_helper(tmp_path: Path):
    """Unit helper: empty / jpg+png+webp+gif / ignore txt / case-insensitive sort.
    RU: Юнит-хелпер: пусто / jpg+png+webp+gif / txt игнор / сортировка без учёта регистра.
    """
    empty = tmp_path / "empty"
    empty.mkdir()
    assert app_module.list_background_files(empty) == []
    assert app_module.list_background_files(tmp_path / "missing") == []

    folder = tmp_path / "mix"
    folder.mkdir()
    (folder / "b.jpg").write_bytes(_MIN_JPEG)
    (folder / "A.jpeg").write_bytes(_MIN_JPEG)
    (folder / "c.PNG").write_bytes(_MIN_PNG)
    (folder / "d.webp").write_bytes(_MIN_WEBP)
    (folder / "e.gif").write_bytes(_MIN_GIF)
    (folder / "notes.txt").write_text("x", encoding="utf-8")
    assert app_module.list_background_files(folder) == [
        "A.jpeg",
        "b.jpg",
        "c.PNG",
        "d.webp",
        "e.gif",
    ]


def test_index_includes_background_rotator(flask_client):
    """Index HTML includes rotator markup, MIME map, settings-driven interval.
    RU: index HTML содержит разметку ротатора, MIME-карту, интервал из settings.
    """
    res = flask_client.get("/")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert 'id="bg-rotator"' in html
    assert "function initBackgrounds" in html
    assert "/api/backgrounds" in html
    assert "BG_MIME_BY_EXT" in html
    assert '".png": "image/png"' in html
    assert '".webp": "image/webp"' in html
    assert '".gif": "image/gif"' in html
    assert "isAllowedBackgroundUrl" in html
    assert "bgRotateMs" in html
    assert "restartBackgroundTimer" in html
    assert 'id="bg-rotate-seconds"' in html
    assert "backgroundRotateSeconds" in html


def test_background_rotate_seconds_helper(sound_manager):
    """background_rotate_seconds persists, clamps 5–600, rejects non-numbers.
    RU: background_rotate_seconds сохраняется, clamp 5–600, отклоняет не-числа.
    """
    from sound_manager import (
        DEFAULT_BACKGROUND_ROTATE_SECONDS,
        SoundManager,
        SoundManagerError,
    )

    assert sound_manager.get_background_rotate_seconds() == DEFAULT_BACKGROUND_ROTATE_SECONDS
    assert sound_manager.set_background_rotate_seconds(30) == 30
    assert sound_manager.get_background_rotate_seconds() == 30
    assert SoundManager.clamp_background_rotate_seconds(1) == 5
    assert SoundManager.clamp_background_rotate_seconds(999) == 600
    assert SoundManager.clamp_background_rotate_seconds(45.4) == 45
    snap = sound_manager.get_settings()
    assert snap["backgroundRotateSeconds"] == 30
    assert snap["defaults"]["backgroundRotateSeconds"] == DEFAULT_BACKGROUND_ROTATE_SECONDS
    assert snap["defaults"]["minBackgroundRotateSeconds"] == 5
    assert snap["defaults"]["maxBackgroundRotateSeconds"] == 600

    with pytest.raises(SoundManagerError) as exc:
        sound_manager.set_background_rotate_seconds("slow")
    assert exc.value.status_code == 400


def test_api_settings_background_rotate_seconds(flask_client):
    """GET/PATCH /api/settings exposes backgroundRotateSeconds (snake_case alias too).
    RU: GET/PATCH /api/settings отдаёт backgroundRotateSeconds (и snake_case алиас).
    """
    from sound_manager import DEFAULT_BACKGROUND_ROTATE_SECONDS

    got = flask_client.get("/api/settings")
    assert got.status_code == 200
    body = got.get_json()
    assert body["ok"] is True
    assert body["settings"]["backgroundRotateSeconds"] == DEFAULT_BACKGROUND_ROTATE_SECONDS

    patched = flask_client.patch(
        "/api/settings",
        json={"backgroundRotateSeconds": 120},
    )
    assert patched.status_code == 200
    patched_body = patched.get_json()
    assert patched_body["backgroundRotateSeconds"] == 120
    assert patched_body["settings"]["backgroundRotateSeconds"] == 120

    snake = flask_client.patch(
        "/api/settings",
        json={"background_rotate_seconds": 8},
    )
    assert snake.status_code == 200
    assert snake.get_json()["settings"]["backgroundRotateSeconds"] == 8

    clamped = flask_client.patch(
        "/api/settings",
        json={"backgroundRotateSeconds": 2},
    )
    assert clamped.status_code == 200
    assert clamped.get_json()["settings"]["backgroundRotateSeconds"] == 5

    # Empty body still 400; targetLufs alone still ok (rotate unchanged).
    # RU: Пустое тело всё ещё 400; один targetLufs ок (rotate не трогаем).
    missing = flask_client.patch("/api/settings", json={})
    assert missing.status_code == 400

    lufs_only = flask_client.patch("/api/settings", json={"targetLufs": -16})
    assert lufs_only.status_code == 200
    assert lufs_only.get_json()["settings"]["backgroundRotateSeconds"] == 5
