"""Tests for rotating JPG backgrounds list/serve API.
RU: Тесты API списка/отдачи вращающихся JPG-фонов.
"""

from __future__ import annotations

from pathlib import Path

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


def test_list_and_serve_only_jpg(flask_client, tmp_library):
    """List/serve only .jpg/.jpeg; ignore png/txt; serve bytes for JPEG.
    RU: Список/отдача только .jpg/.jpeg; png/txt игнор; байты JPEG отдаются.
    """
    _upload_dir, _db_path, backgrounds_dir = tmp_library
    (backgrounds_dir / "zeta.jpg").write_bytes(_MIN_JPEG)
    (backgrounds_dir / "Alpha.JPEG").write_bytes(_MIN_JPEG)
    (backgrounds_dir / "skip.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (backgrounds_dir / "notes.txt").write_text("not an image", encoding="utf-8")
    (backgrounds_dir / "nested").mkdir()
    (backgrounds_dir / "nested" / "deep.jpg").write_bytes(_MIN_JPEG)

    listed = flask_client.get("/api/backgrounds")
    assert listed.status_code == 200
    body = listed.get_json()
    assert body["ok"] is True
    names = [item["name"] for item in body["backgrounds"]]
    # Case-insensitive sort; only top-level JPEG files.
    # RU: Сортировка без учёта регистра; только JPEG на верхнем уровне.
    assert names == ["Alpha.JPEG", "zeta.jpg"]
    assert all(item["url"] == f"/backgrounds/{item['name']}" for item in body["backgrounds"])

    served = flask_client.get("/backgrounds/zeta.jpg")
    assert served.status_code == 200
    assert served.data == _MIN_JPEG
    served.close()

    upper = flask_client.get("/backgrounds/Alpha.JPEG")
    assert upper.status_code == 200
    assert upper.data == _MIN_JPEG
    upper.close()

    # Non-JPEG under /backgrounds is rejected even if the file exists.
    # RU: Не-JPEG под /backgrounds отклоняется, даже если файл есть.
    png = flask_client.get("/backgrounds/skip.png")
    assert png.status_code == 404

    missing = flask_client.get("/backgrounds/nope.jpg")
    assert missing.status_code == 404


def test_list_background_files_helper(tmp_path: Path):
    """Unit helper: empty / only-jpg / case-insensitive sort.
    RU: Юнит-хелпер: пусто / только jpg / сортировка без учёта регистра.
    """
    empty = tmp_path / "empty"
    empty.mkdir()
    assert app_module.list_background_files(empty) == []
    assert app_module.list_background_files(tmp_path / "missing") == []

    folder = tmp_path / "mix"
    folder.mkdir()
    (folder / "b.jpg").write_bytes(_MIN_JPEG)
    (folder / "A.jpeg").write_bytes(_MIN_JPEG)
    (folder / "c.PNG").write_bytes(b"x")
    assert app_module.list_background_files(folder) == ["A.jpeg", "b.jpg"]


def test_index_includes_background_rotator(flask_client):
    """Index HTML includes rotator markup and initBackgrounds hook.
    RU: index HTML содержит разметку ротатора и вызов initBackgrounds.
    """
    res = flask_client.get("/")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert 'id="bg-rotator"' in html
    assert "function initBackgrounds" in html
    assert "/api/backgrounds" in html
