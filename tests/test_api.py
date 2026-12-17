"""Flask API tests via test client (no Discord token).
RU: Тесты Flask API через test client (без Discord-токена).
"""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from tests.helpers import make_wav_bytes


def _upload(
    client,
    filename: str = "tone.wav",
    nickname: str | None = "Tone",
    tags: str = "",
    *,
    seed: str | None = None,
):
    """POST a multipart track upload to /api/tracks.
    RU: POST multipart-загрузки трека на /api/tracks.

    ``seed`` defaults to ``filename`` so different names get distinct audio bytes
    (content-hash uniqueness). Pass the same seed to assert duplicate rejection.
    RU: ``seed`` по умолчанию = ``filename``, чтобы разные имена давали разное аудио
    (уникальность по content-hash). Один и тот же seed — для проверки отказа дубля.
    """
    # Default seed mixes filename + nickname so multi-upload tests stay unique.
    # RU: Seed по умолчанию смешивает filename + nickname, чтобы мульти-загрузки оставались уникальными.
    effective_seed = seed if seed is not None else f"{filename}|{nickname or ''}"
    data = {
        "file": (io.BytesIO(make_wav_bytes(seed=effective_seed)), filename),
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
    """Index page loads with askText + askConfirm modals (not window.prompt/confirm for those flows).
    RU: Главная открывается с модалами askText + askConfirm (не window.prompt/confirm для этих потоков).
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
    # Track delete must use askConfirm message box (SOU-42).
    # RU: Удаление трека должно использовать askConfirm message box (SOU-42).
    assert "function askConfirm" in html
    assert 'id="confirm-modal"' in html
    assert 'id="confirm-modal-message"' in html
    # Library sort + existing-tag filter chips (clear filter included).
    # RU: Сортировка библиотеки + чипы фильтра по существующим тегам (со сбросом).
    assert 'id="track-sort"' in html
    assert 'id="tag-filter-chips"' in html
    assert 'id="btn-clear-tag-filter"' in html
    assert "function renderTagFilterChips" in html
    assert 'params.append("tag"' in html
    assert 'params.set("sort"' in html
    # Free-space label + refresh near upload (SOU-22): DOM ids, helpers, GET path.
    # RU: Подпись свободного места + refresh у загрузки (SOU-22): id DOM, хелперы, GET-путь.
    assert 'id="disk-free"' in html
    assert 'id="btn-upload"' in html
    assert "function refreshDisk" in html
    assert "function renderDisk" in html
    assert "function formatGiB" in html
    assert 'api("/api/disk")' in html


def test_disk_usage_endpoint(flask_client):
    """GET /api/disk reports uploads-volume free/total via shutil.disk_usage (SOU-22).
    RU: GET /api/disk отдаёт свободное/всего тома uploads через shutil.disk_usage (SOU-22).

    Contract: path matches create_app UPLOAD_DIR, byte fields are non-negative ints,
    minFreeBytes is the 1 GiB constant, and uploadAllowed matches free >= min.
    RU: Контракт: path = UPLOAD_DIR из create_app, байтовые поля — неотрицательные int,
    minFreeBytes — константа 1 ГиБ, uploadAllowed соответствует free >= min.
    """
    import app as app_module

    res = flask_client.get("/api/disk")
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    disk = body["disk"]
    assert disk["path"] == str(app_module.UPLOAD_DIR)
    assert isinstance(disk["freeBytes"], int) and disk["freeBytes"] >= 0
    assert isinstance(disk["totalBytes"], int) and disk["totalBytes"] > 0
    assert isinstance(disk["usedBytes"], int) and disk["usedBytes"] >= 0
    assert disk["minFreeBytes"] == app_module.MIN_UPLOAD_FREE_BYTES
    assert disk["uploadAllowed"] is (disk["freeBytes"] >= app_module.MIN_UPLOAD_FREE_BYTES)
    # free + used should not exceed total (filesystem accounting can leave slack).
    # RU: free + used не должны превышать total (у ФС бывает запас в учёте).
    assert disk["freeBytes"] + disk["usedBytes"] <= disk["totalBytes"]


def test_upload_rejected_when_disk_below_one_gib(flask_client, monkeypatch):
    """POST /api/tracks returns 507 JSON when uploads free space is under 1 GiB.
    RU: POST /api/tracks возвращает JSON 507, если свободно на uploads < 1 ГиБ.

    Mocks shutil.disk_usage so the real temp volume (usually large) cannot mask the guard.
    Asserts RU error toast text, code, embedded disk snapshot, and that no track was saved.
    RU: Мокает shutil.disk_usage, чтобы реальный temp-том (обычно большой) не скрыл guard.
    Проверяет RU-текст тоста, code, вложенный снимок disk и что трек не сохранён.
    """
    import app as app_module
    from collections import namedtuple

    Usage = namedtuple("Usage", "total used free")
    # 512 MiB free — under the 1 GiB guard (exact freeBytes echoed in the 507 body).
    # RU: 512 МиБ свободно — ниже порога 1 ГиБ (точный freeBytes в теле 507).
    low = Usage(total=10 * 1024 ** 3, used=9 * 1024 ** 3 + 512 * 1024 ** 2, free=512 * 1024 ** 2)
    monkeypatch.setattr(app_module.shutil, "disk_usage", lambda _path: low)

    res = _upload(flask_client, nickname="Blocked")
    assert res.status_code == 507
    body = res.get_json()
    assert body["ok"] is False
    assert body["error"] == app_module.INSUFFICIENT_DISK_ERROR_RU
    assert body["code"] == "insufficient_disk"
    assert body["disk"]["freeBytes"] == low.free
    assert body["disk"]["uploadAllowed"] is False
    assert body["disk"]["minFreeBytes"] == app_module.MIN_UPLOAD_FREE_BYTES
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []


def test_upload_allowed_when_disk_above_one_gib(flask_client, monkeypatch):
    """POST /api/tracks still succeeds when mocked free space is above 1 GiB.
    RU: POST /api/tracks всё ещё успешен, когда mocked свободно > 1 ГиБ.

    Pins disk_usage above the guard so CI hosts with unusual free space stay deterministic.
    Complements the reject test: same mock seam, opposite side of the threshold.
    RU: Фиксирует disk_usage выше порога, чтобы CI с необычным свободным местом был детерминирован.
    Дополняет reject-тест: тот же шов мока, другая сторона порога.
    """
    import app as app_module
    from collections import namedtuple

    Usage = namedtuple("Usage", "total used free")
    plenty = Usage(total=100 * 1024 ** 3, used=50 * 1024 ** 3, free=50 * 1024 ** 3)
    monkeypatch.setattr(app_module.shutil, "disk_usage", lambda _path: plenty)

    res = _upload(flask_client, nickname="OkSpace")
    assert res.status_code == 201
    body = res.get_json()
    assert body["ok"] is True
    assert body["track"]["nickname"] == "OkSpace"
    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert len(listed) == 1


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
    assert track["volume"] == 1.0
    track_id = track["id"]

    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert len(listed) == 1
    assert listed[0]["volume"] == 1.0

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
    assert renamed.get_json()["track"]["volume"] == 1.0

    tagged = flask_client.patch(
        f"/api/tracks/{track_id}",
        json={"tags": ["sfx", "meme"]},
    )
    assert tagged.status_code == 200
    assert tagged.get_json()["track"]["tags"] == ["sfx", "meme"]
    assert tagged.get_json()["track"]["nickname"] == "Beta"

    volumed = flask_client.patch(
        f"/api/tracks/{track_id}",
        json={"volume": 1.5},
    )
    assert volumed.status_code == 200
    assert volumed.get_json()["track"]["volume"] == pytest.approx(1.5)
    assert volumed.get_json()["track"]["nickname"] == "Beta"

    clamped = flask_client.patch(
        f"/api/tracks/{track_id}",
        json={"volume": 99},
    )
    assert clamped.status_code == 200
    assert clamped.get_json()["track"]["volume"] == 2.0

    both = flask_client.patch(
        f"/api/tracks/{track_id}",
        json={"nickname": "Gamma", "tags": "intro, outro", "volume": 0.25},
    )
    assert both.status_code == 200
    assert both.get_json()["track"]["nickname"] == "Gamma"
    assert both.get_json()["track"]["tags"] == ["intro", "outro"]
    assert both.get_json()["track"]["volume"] == pytest.approx(0.25)

    cleared = flask_client.patch(
        f"/api/tracks/{track_id}",
        json={"tags": []},
    )
    assert cleared.status_code == 200
    assert cleared.get_json()["track"]["tags"] == []
    assert cleared.get_json()["track"]["volume"] == pytest.approx(0.25)

    missing_fields = flask_client.patch(f"/api/tracks/{track_id}", json={})
    assert missing_fields.status_code == 400

    deleted = flask_client.delete(f"/api/tracks/{track_id}")
    assert deleted.status_code == 200
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []


def test_upload_duplicate_content_returns_json_409(flask_client):
    """POST /api/tracks rejects byte-identical audio with clear RU JSON error.
    RU: POST /api/tracks отклоняет байт-идентичное аудио с ясным RU JSON-ошибкой.

    Contract: HTTP 409, ok=false, code=duplicate_track, error starts with the RU
    constant and names the existing track; existingTrack.id matches the first row.
    UI toasts ``error`` as-is (see upload-form submit handler).
    RU: Контракт: HTTP 409, ok=false, code=duplicate_track, error начинается с RU-
    константы и называет существующий трек; existingTrack.id = первая строка.
    UI показывает ``error`` как есть (см. submit обработчик upload-form).
    """
    from sound_manager import DUPLICATE_TRACK_CODE, DUPLICATE_TRACK_ERROR_RU

    first = _upload(flask_client, filename="a.wav", nickname="Alpha", seed="dup-payload")
    assert first.status_code == 201
    track = first.get_json()["track"]
    assert track["contentHash"]

    # Same bytes, different original filename + nickname → still a duplicate.
    # RU: Те же байты, другое original filename + nickname → всё равно дубль.
    dup = _upload(flask_client, filename="b.wav", nickname="Beta", seed="dup-payload")
    assert dup.status_code == 409
    assert dup.content_type.startswith("application/json")
    body = dup.get_json()
    assert body["ok"] is False
    assert body["code"] == DUPLICATE_TRACK_CODE
    assert body["error"].startswith(DUPLICATE_TRACK_ERROR_RU)
    assert "Alpha" in body["error"]
    assert body["existingTrack"]["id"] == track["id"]
    assert body["existingTrack"]["nickname"] == "Alpha"
    assert flask_client.get("/api/tracks").get_json()["tracks"] == [track]

    # Different audio content is accepted even with a reused display nickname.
    # RU: Другое аудио принимается даже при повторном никнейме.
    other = _upload(flask_client, filename="c.wav", nickname="Alpha", seed="other-payload")
    assert other.status_code == 201
    assert len(flask_client.get("/api/tracks").get_json()["tracks"]) == 2


def test_index_duplicate_upload_ui_contract(flask_client):
    """Index HTML wires upload errors (incl. duplicate RU) into the error toast.
    RU: HTML главной показывает ошибки загрузки (вкл. RU дубля) в error-тосте.

    Create uses XHR uploadTrackWithProgress → POST /api/tracks (not fetch api()).
    RU: Создание идёт через XHR uploadTrackWithProgress → POST /api/tracks (не fetch api()).
    """
    html = flask_client.get("/").data.decode("utf-8")
    assert 'id="upload-form"' in html
    assert "function uploadTrackWithProgress" in html
    assert 'xhr.open("POST", "/api/tracks")' in html
    assert "toast(err.message, true)" in html
    assert "duplicate" in html.lower() or "дубл" in html.lower()


@pytest.mark.parametrize("filename", ["tone.ogg", "tone.opus"])
def test_upload_accepts_ogg_and_opus(flask_client, filename):
    """POST /api/tracks accepts ``.ogg`` / ``.opus`` filenames on the allow-list.
    RU: POST /api/tracks принимает ``.ogg`` / ``.opus`` из allow-list.
    """
    res = _upload(flask_client, filename=filename, nickname="OggOpus")
    assert res.status_code == 201
    track = res.get_json()["track"]
    assert track["originalName"] == filename
    assert Path(track["filename"]).suffix.lower() in {".ogg", ".opus"}


@pytest.mark.parametrize("filename", ["notes.txt", "clip.aac", "song.wma"])
def test_upload_rejects_disallowed_extension(flask_client, filename):
    """POST /api/tracks still rejects non-allow-listed extensions with 400.
    RU: POST /api/tracks по-прежнему отклоняет расширения вне allow-list с 400.
    """
    res = _upload(flask_client, filename=filename, nickname="Nope")
    assert res.status_code == 400
    body = res.get_json()
    assert body["ok"] is False
    assert "Unsupported format" in body["error"]
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []


def test_index_upload_accept_lists_ogg_opus(flask_client):
    """Upload file input advertises ``.ogg`` / ``.opus`` in label + accept=.
    RU: Поле загрузки рекламирует ``.ogg`` / ``.opus`` в label и accept=.
    """
    html = flask_client.get("/").data.decode("utf-8")
    assert 'accept=".mp3,.wav,.flac,.m4a,.ogg,.opus,audio/*"' in html
    assert ".ogg" in html and ".opus" in html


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


def test_suggest_tags_endpoint(flask_client):
    """GET /api/tracks/suggest-tags returns matching library tags (SOU-34).
    RU: GET /api/tracks/suggest-tags возвращает совпавшие теги библиотеки (SOU-34).
    """
    _upload(flask_client, filename="lib.wav", nickname="Lib", tags="sfx, meme")

    res = flask_client.get(
        "/api/tracks/suggest-tags",
        query_string={"filename": "pack_SFX_01.mp3", "nickname": "funny meme"},
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    assert body["suggestedTags"] == ["meme", "sfx"]
    assert body["filename"] == "pack_SFX_01.mp3"
    assert body["nickname"] == "funny meme"

    empty = flask_client.get("/api/tracks/suggest-tags").get_json()
    assert empty["ok"] is True
    assert empty["suggestedTags"] == []

    none = flask_client.get(
        "/api/tracks/suggest-tags",
        query_string={"filename": "nope.wav"},
    ).get_json()
    assert none["suggestedTags"] == []


def test_list_tracks_filter_and_sort(flask_client):
    """GET /api/tracks supports tag OR-filter, sort modes, and availableTags.
    RU: GET /api/tracks поддерживает OR-фильтр тегов, режимы sort и availableTags.
    """
    _upload(flask_client, filename="a.wav", nickname="Charlie", tags="sfx, intro")
    _upload(flask_client, filename="b.wav", nickname="Alpha", tags="meme")
    _upload(flask_client, filename="c.wav", nickname="Bravo", tags="sfx, meme")

    empty_filter = flask_client.get("/api/tracks")
    assert empty_filter.status_code == 200
    body = empty_filter.get_json()
    assert body["ok"] is True
    assert body["sort"] == "index"
    assert body["filterTags"] == []
    assert body["availableTags"] == ["intro", "meme", "sfx"]
    assert [t["nickname"] for t in body["tracks"]] == ["Charlie", "Alpha", "Bravo"]
    assert all("createdAt" in t for t in body["tracks"])

    # OR-match: sfx matches Charlie + Bravo (not Alpha-only meme).
    # RU: ИЛИ: sfx → Charlie + Bravo (не Alpha только с meme).
    by_sfx = flask_client.get("/api/tracks?tag=sfx").get_json()
    assert by_sfx["filterTags"] == ["sfx"]
    assert [t["nickname"] for t in by_sfx["tracks"]] == ["Charlie", "Bravo"]
    # availableTags stays full-library even while filtered.
    # RU: availableTags остаётся по всей библиотеке даже при фильтре.
    assert by_sfx["availableTags"] == ["intro", "meme", "sfx"]

    # Repeated / comma tags de-dupe; OR across selected.
    # RU: Повтор / теги через запятую без дублей; ИЛИ по выбранным.
    multi = flask_client.get("/api/tracks?tags=meme,sfx&tag=meme").get_json()
    assert set(multi["filterTags"]) == {"meme", "sfx"}
    assert {t["nickname"] for t in multi["tracks"]} == {"Charlie", "Alpha", "Bravo"}

    by_name = flask_client.get("/api/tracks?sort=name").get_json()
    assert by_name["sort"] == "name"
    assert [t["nickname"] for t in by_name["tracks"]] == ["Alpha", "Bravo", "Charlie"]

    by_tag = flask_client.get("/api/tracks?sort=tag").get_json()
    assert by_tag["sort"] == "tag"
    # First tag A–Z: Alpha(meme), Bravo(sfx), Charlie(sfx) — meme before sfx;
    # among sfx, Bravo before Charlie by name.
    # RU: Первый тег A–Z: Alpha(meme), Bravo(sfx), Charlie(sfx) — meme раньше sfx;
    # среди sfx Bravo раньше Charlie по имени.
    assert [t["nickname"] for t in by_tag["tracks"]] == ["Alpha", "Bravo", "Charlie"]

    by_date = flask_client.get("/api/tracks?sort=date").get_json()
    assert by_date["sort"] == "date"
    assert len(by_date["tracks"]) == 3

    # Combined: filter meme + sort name → Alpha, Bravo.
    # RU: Вместе: фильтр meme + sort name → Alpha, Bravo.
    combo = flask_client.get("/api/tracks?tag=meme&sort=name").get_json()
    assert [t["nickname"] for t in combo["tracks"]] == ["Alpha", "Bravo"]

    bad = flask_client.get("/api/tracks?sort=nope")
    assert bad.status_code == 400
    assert "sort" in bad.get_json()["error"].lower()


def test_list_tracks_pagination(flask_client):
    """GET /api/tracks optional page/limit; omit → full list; filter/sort first.
    RU: GET /api/tracks опциональные page/limit; без них — полный список; сначала фильтр/sort.
    """
    for name in ("A", "B", "C", "D", "E"):
        _upload(flask_client, filename=f"{name}.wav", nickname=name, tags="sfx" if name != "E" else "meme")

    # Omit page/limit → full list; total present; no page metadata.
    # RU: Без page/limit → полный список; total есть; без page-метаданных.
    full = flask_client.get("/api/tracks").get_json()
    assert full["ok"] is True
    assert full["total"] == 5
    assert len(full["tracks"]) == 5
    assert "page" not in full
    assert "limit" not in full
    assert "pages" not in full

    # First page of 2.
    # RU: Первая страница по 2.
    page1 = flask_client.get("/api/tracks?page=1&limit=2").get_json()
    assert page1["total"] == 5
    assert page1["page"] == 1
    assert page1["limit"] == 2
    assert page1["pages"] == 3
    assert [t["nickname"] for t in page1["tracks"]] == ["A", "B"]

    # Middle / last pages; past-end → empty slice, same total.
    # RU: Средняя / последняя; за концом → пустой срез, тот же total.
    page2 = flask_client.get("/api/tracks?page=2&limit=2").get_json()
    assert [t["nickname"] for t in page2["tracks"]] == ["C", "D"]
    page3 = flask_client.get("/api/tracks?page=3&limit=2").get_json()
    assert [t["nickname"] for t in page3["tracks"]] == ["E"]
    past = flask_client.get("/api/tracks?page=9&limit=2").get_json()
    assert past["tracks"] == []
    assert past["total"] == 5
    assert past["pages"] == 3

    # limit alone → page defaults to 1; page alone → default limit.
    # RU: только limit → page=1; только page → default limit.
    only_limit = flask_client.get("/api/tracks?limit=2").get_json()
    assert only_limit["page"] == 1
    assert only_limit["limit"] == 2
    assert [t["nickname"] for t in only_limit["tracks"]] == ["A", "B"]
    only_page = flask_client.get("/api/tracks?page=1").get_json()
    assert only_page["page"] == 1
    assert only_page["limit"] == DEFAULT_PAGE_LIMIT
    assert len(only_page["tracks"]) == 5

    # Filter + sort apply before the page slice.
    # RU: Фильтр + sort применяются до среза страницы.
    combo = flask_client.get("/api/tracks?tag=sfx&sort=name&page=1&limit=2").get_json()
    assert combo["total"] == 4
    assert combo["pages"] == 2
    assert combo["filterTags"] == ["sfx"]
    assert combo["sort"] == "name"
    assert [t["nickname"] for t in combo["tracks"]] == ["A", "B"]
    combo2 = flask_client.get("/api/tracks?tag=sfx&sort=name&page=2&limit=2").get_json()
    assert [t["nickname"] for t in combo2["tracks"]] == ["C", "D"]
    # availableTags stays full-library under pagination.
    # RU: availableTags остаётся по всей библиотеке при пагинации.
    assert combo["availableTags"] == ["meme", "sfx"]

    # Validation: non-positive / non-int / oversize limit.
    # RU: Валидация: неположительные / не int / слишком большой limit.
    assert flask_client.get("/api/tracks?page=0&limit=2").status_code == 400
    assert flask_client.get("/api/tracks?page=1&limit=0").status_code == 400
    assert flask_client.get("/api/tracks?page=abc&limit=2").status_code == 400
    over = flask_client.get(f"/api/tracks?page=1&limit={MAX_PAGE_LIMIT + 1}")
    assert over.status_code == 400
    assert "limit" in over.get_json()["error"].lower()


def test_list_tracks_name_query(flask_client):
    """GET /api/tracks?q= filters the display name before sort and page slice.
    RU: GET /api/tracks?q= фильтрует отображаемое имя до sort и среза страницы.
    """
    import app as app_module

    empty = flask_client.get("/api/tracks?q=anything").get_json()
    assert empty["ok"] is True
    assert empty["tracks"] == []
    assert empty["total"] == 0
    assert empty["libraryTotal"] == 0
    assert empty["query"] == "anything"

    _upload(flask_client, filename="hidden-meme.wav", nickname="Alpha", tags="secret")
    _upload(flask_client, filename="beta.wav", nickname="Бета", tags="sfx")
    _upload(flask_client, filename="tea.wav", nickname="Чайка", tags="sfx")
    saved = _upload(flask_client, filename="Fallback-Song.wav", nickname="Temp", tags="meme")
    blank_id = saved.get_json()["track"]["id"]
    with sqlite3.connect(app_module.DB_PATH) as conn:
        conn.execute(
            "UPDATE tracks SET nickname = '' WHERE id = ?",
            (blank_id,),
        )
        conn.commit()

    # Omit q, or whitespace q, → the normal list.
    # RU: Без q или q из пробелов → обычный список.
    full = flask_client.get("/api/tracks").get_json()
    assert full["query"] == ""
    assert full["libraryTotal"] == 4
    assert full["total"] == 4
    assert "page" not in full
    spaces = flask_client.get("/api/tracks", query_string={"q": "   "}).get_json()
    assert spaces["query"] == ""
    assert spaces["total"] == 4

    alpha = flask_client.get("/api/tracks?q=alp").get_json()
    assert alpha["query"] == "alp"
    assert alpha["libraryTotal"] == 4
    assert alpha["total"] == 1
    assert [t["nickname"] for t in alpha["tracks"]] == ["Alpha"]
    # Nickname wins over originalName; tags are not searched.
    # RU: Nickname важнее originalName; теги не ищутся.
    assert flask_client.get("/api/tracks?q=hidden").get_json()["tracks"] == []
    assert flask_client.get("/api/tracks?q=secret").get_json()["total"] == 0

    cyr = flask_client.get("/api/tracks?q=ЧАЙ").get_json()
    assert [t["nickname"] for t in cyr["tracks"]] == ["Чайка"]

    fallback = flask_client.get("/api/tracks?q=SONG").get_json()
    assert [t["id"] for t in fallback["tracks"]] == [blank_id]
    assert fallback["total"] == 1
    assert fallback["libraryTotal"] == 4

    # Tag AND name, sort, then page. Cyrillic "а" hits Бета and Чайка (both sfx).
    # RU: Тег И имя, sort, затем страница. «а» попадает в Бета и Чайка (оба sfx).
    page1 = flask_client.get("/api/tracks?q=а&tag=sfx&sort=name&page=1&limit=1").get_json()
    assert page1["query"] == "а"
    assert page1["filterTags"] == ["sfx"]
    assert page1["sort"] == "name"
    assert page1["total"] == 2
    assert page1["pages"] == 2
    assert page1["page"] == 1
    assert page1["libraryTotal"] == 4
    assert [t["nickname"] for t in page1["tracks"]] == ["Бета"]
    page2 = flask_client.get("/api/tracks?q=а&tag=sfx&sort=name&page=2&limit=1").get_json()
    assert [t["nickname"] for t in page2["tracks"]] == ["Чайка"]
    # Alpha is not in the sfx pool; a miss keeps libraryTotal.
    # RU: Alpha не в пуле sfx; пустой ответ сохраняет libraryTotal.
    miss = flask_client.get("/api/tracks?q=alpha&tag=sfx").get_json()
    assert miss["tracks"] == []
    assert miss["total"] == 0
    assert miss["libraryTotal"] == 4


def test_track_name_search_ui_contract(flask_client):
    """Index search field filters the library by display name as you type.
    RU: Поле поиска на главной фильтрует библиотеку по отображаемому имени при вводе.
    """
    html = flask_client.get("/").data.decode("utf-8")
    assert 'id="track-search"' in html
    assert 'type="text"' in html
    assert 'placeholder="Название трека"' in html
    assert 'aria-label="Поиск по названию"' in html
    assert "function trackDisplayName" in html
    assert "function emptyTrackListHint" in html
    assert 'params.set("q", query)' in html
    assert 'trackSearchInput.addEventListener("input"' in html
    assert "Ничего не найдено" in html
    assert "Нет треков с таким названием" in html
    assert "Нет треков с таким названием и выбранными тегами" in html
    assert "Библиотека пуста" in html
    assert "libraryTotal" in html


def test_queue_endpoints(flask_client):
    """Cover enqueue/list/remove/clear queue HTTP endpoints.
    RU: Покрывает HTTP-эндпоинты enqueue/list/remove/clear очереди.
    """
    track = _upload(flask_client).get_json()["track"]

    missing = flask_client.post("/api/queue", json={})
    assert missing.status_code == 400

    enq = flask_client.post("/api/queue", json={"trackId": track["id"]})
    assert enq.status_code == 201
    body = enq.get_json()
    item_id = body["item"]["itemId"]
    assert len(body["queue"]) == 1
    assert body["item"]["volume"] == 1.0
    # Snapshot exposes pending-only maxSize (default 15; NP excluded).
    # RU: Snapshot отдаёт maxSize только для pending (дефолт 15; NP вне лимита).
    assert body["maxSize"] == 15

    q = flask_client.get("/api/queue").get_json()
    assert q["nowPlaying"] is None
    assert q["progress"] is None
    assert q["maxSize"] == 15
    assert q["queue"][0]["itemId"] == item_id
    assert q["queue"][0]["volume"] == 1.0

    removed = flask_client.delete(f"/api/queue/{item_id}")
    assert removed.status_code == 200
    assert removed.get_json()["queue"] == []

    flask_client.post("/api/queue", json={"trackId": track["id"]})
    cleared = flask_client.post("/api/queue/clear")
    assert cleared.status_code == 200
    assert cleared.get_json()["queue"] == []


def test_queue_move_reorders_by_index_and_direction(flask_client):
    """POST /api/queue/<itemId>/move supports toIndex and direction up/down (SOU-43).
    RU: POST /api/queue/<itemId>/move поддерживает toIndex и direction up/down (SOU-43).

    Covers happy-path reorder, missing item 404, bad body 400, boundary no-op.
    RU: Happy-path перестановка, нет элемента 404, плохое тело 400, край no-op.
    """
    t1 = _upload(flask_client, filename="one.wav", nickname="One").get_json()["track"]
    t2 = _upload(flask_client, filename="two.wav", nickname="Two").get_json()["track"]
    t3 = _upload(flask_client, filename="three.wav", nickname="Three").get_json()["track"]
    for track in (t1, t2, t3):
        assert flask_client.post("/api/queue", json={"trackId": track["id"]}).status_code == 201

    q = flask_client.get("/api/queue").get_json()["queue"]
    assert [i["title"] for i in q] == ["One", "Two", "Three"]
    a_id, b_id, c_id = q[0]["itemId"], q[1]["itemId"], q[2]["itemId"]

    # Absolute: move first item to the end.
    # RU: Абсолютно: первый элемент в конец.
    moved = flask_client.post(f"/api/queue/{a_id}/move", json={"toIndex": 2})
    assert moved.status_code == 200
    body = moved.get_json()
    assert body["ok"] is True
    assert [i["itemId"] for i in body["queue"]] == [b_id, c_id, a_id]

    # Relative: move former first (now last) up one → middle.
    # RU: Относительно: бывший первый (сейчас последний) вверх на один → середина.
    up = flask_client.post(f"/api/queue/{a_id}/move", json={"direction": "up"})
    assert up.status_code == 200
    assert [i["itemId"] for i in up.get_json()["queue"]] == [b_id, a_id, c_id]

    down = flask_client.post(f"/api/queue/{a_id}/move", json={"direction": "down"})
    assert down.status_code == 200
    assert [i["itemId"] for i in down.get_json()["queue"]] == [b_id, c_id, a_id]

    # Boundary up on head is ok and leaves order unchanged.
    # RU: Up у головы — ok, порядок без изменений.
    head_up = flask_client.post(f"/api/queue/{b_id}/move", json={"direction": "up"})
    assert head_up.status_code == 200
    assert [i["itemId"] for i in head_up.get_json()["queue"]] == [b_id, c_id, a_id]

    missing = flask_client.post("/api/queue/does-not-exist/move", json={"direction": "up"})
    assert missing.status_code == 404
    assert missing.get_json()["ok"] is False

    bad = flask_client.post(f"/api/queue/{b_id}/move", json={})
    assert bad.status_code == 400
    assert "toIndex" in bad.get_json()["error"] or "direction" in bad.get_json()["error"]

    bad_dir = flask_client.post(f"/api/queue/{b_id}/move", json={"direction": "sideways"})
    assert bad_dir.status_code == 400

    bad_idx = flask_client.post(f"/api/queue/{b_id}/move", json={"toIndex": "nope"})
    assert bad_idx.status_code == 400


def test_queue_move_buttons_in_index(flask_client):
    """Queue rows expose ↑/↓ wired to POST /api/queue/<id>/move (SOU-43).
    RU: Строки очереди показывают ↑/↓ к POST /api/queue/<id>/move (SOU-43).
    """
    html = flask_client.get("/").get_data(as_text=True)
    assert 'data-act="up"' in html
    assert 'data-act="down"' in html
    assert "/api/queue/${item.itemId}/move" in html
    assert 'JSON.stringify({ direction })' in html
    assert "Move up / Вверх" in html
    assert "Move down / Вниз" in html


def test_queue_enqueue_rejects_when_full(flask_client):
    """POST /api/queue and /api/queue/random return 409 when pending queue is full.
    RU: POST /api/queue и /api/queue/random возвращают 409 при полной pending-очереди.

    Fills the default 15 pending slots, then asserts RU error toast text, code,
    maxSize, and that length stays 15 (now-playing is not required for the cap).
    RU: Заполняет 15 pending-слотов по умолчанию, затем проверяет RU-текст тоста,
    code, maxSize и что длина остаётся 15 (now-playing для лимита не нужен).
    """
    from queue_service import DEFAULT_MAX_QUEUE_SIZE, QUEUE_FULL_ERROR_RU

    track = _upload(flask_client).get_json()["track"]
    for _ in range(DEFAULT_MAX_QUEUE_SIZE):
        res = flask_client.post("/api/queue", json={"trackId": track["id"]})
        assert res.status_code == 201

    snap = flask_client.get("/api/queue").get_json()
    assert len(snap["queue"]) == DEFAULT_MAX_QUEUE_SIZE
    assert snap["maxSize"] == DEFAULT_MAX_QUEUE_SIZE

    full = flask_client.post("/api/queue", json={"trackId": track["id"]})
    assert full.status_code == 409
    body = full.get_json()
    assert body["ok"] is False
    assert body["error"] == QUEUE_FULL_ERROR_RU
    assert body["code"] == "queue_full"
    assert body["maxSize"] == 15
    assert len(flask_client.get("/api/queue").get_json()["queue"]) == 15

    # Random enqueue shares the same pending cap / reject payload.
    # RU: Случайный enqueue использует тот же лимит pending / тот же отказ.
    random_full = flask_client.post("/api/queue/random", json={})
    assert random_full.status_code == 409
    rbody = random_full.get_json()
    assert rbody["error"] == QUEUE_FULL_ERROR_RU
    assert rbody["code"] == "queue_full"
    assert rbody["maxSize"] == 15
    assert len(flask_client.get("/api/queue").get_json()["queue"]) == 15

    # Batch enqueue also 409s when already full (zero added).
    # RU: Пакетный enqueue тоже даёт 409, когда уже полная (0 добавлено).
    batch_full = flask_client.post(
        "/api/queue/batch",
        json={"trackIds": [track["id"]]},
    )
    assert batch_full.status_code == 409
    assert batch_full.get_json()["error"] == QUEUE_FULL_ERROR_RU
    assert batch_full.get_json()["code"] == "queue_full"


def test_queue_batch_enqueue_partial_cap(flask_client):
    """POST /api/queue/batch enqueues in order and stops at the pending cap.
    RU: POST /api/queue/batch ставит по порядку и останавливается на лимите pending.

    Partial success returns 201 with enqueued/skippedDueToCap; missing id → 404
    before any enqueue; empty trackIds → 400.
    RU: Частичный успех → 201 с enqueued/skippedDueToCap; нет id → 404 до enqueue;
    пустой trackIds → 400.
    """
    from queue_service import DEFAULT_MAX_QUEUE_SIZE

    a = _upload(flask_client, filename="a.wav", nickname="A").get_json()["track"]
    b = _upload(flask_client, filename="b.wav", nickname="B").get_json()["track"]
    c = _upload(flask_client, filename="c.wav", nickname="C").get_json()["track"]

    missing = flask_client.post("/api/queue/batch", json={})
    assert missing.status_code == 400
    assert "trackIds" in missing.get_json()["error"]

    bad = flask_client.post(
        "/api/queue/batch",
        json={"trackIds": [a["id"], "missing-id"]},
    )
    assert bad.status_code == 404
    assert flask_client.get("/api/queue").get_json()["queue"] == []

    # Fill all but one slot, then ask for three — only one should land.
    # RU: Заполняем все слоты кроме одного, просим три — встанет только один.
    for _ in range(DEFAULT_MAX_QUEUE_SIZE - 1):
        assert flask_client.post("/api/queue", json={"trackId": a["id"]}).status_code == 201

    res = flask_client.post(
        "/api/queue/batch",
        json={"trackIds": [a["id"], b["id"], c["id"]]},
    )
    assert res.status_code == 201
    body = res.get_json()
    assert body["ok"] is True
    assert body["requested"] == 3
    assert body["enqueued"] == 1
    assert body["skippedDueToCap"] == 2
    assert len(body["items"]) == 1
    assert body["items"][0]["trackId"] == a["id"]
    assert len(body["queue"]) == DEFAULT_MAX_QUEUE_SIZE
    assert body["maxSize"] == DEFAULT_MAX_QUEUE_SIZE

    # Happy path on a cleared queue: all selected ids enqueue in order (deduped).
    # RU: Happy path на очищенной очереди: все выбранные id встают по порядку (без дублей).
    flask_client.post("/api/queue/clear")
    full = flask_client.post(
        "/api/queue/batch",
        json={"trackIds": [c["id"], b["id"], c["id"], a["id"]]},
    )
    assert full.status_code == 201
    fbody = full.get_json()
    assert fbody["enqueued"] == 3
    assert fbody["requested"] == 3
    assert fbody["skippedDueToCap"] == 0
    assert [item["trackId"] for item in fbody["items"]] == [c["id"], b["id"], a["id"]]


def test_bulk_tags_add_and_replace(flask_client):
    """POST /api/tracks/bulk-tags supports add (union) and replace modes.
    RU: POST /api/tracks/bulk-tags поддерживает режимы add (объединение) и replace.

    Missing id fails closed (no partial write). Invalid mode → 400.
    RU: Нет id — fail-closed (без частичной записи). Неверный mode → 400.
    """
    a = _upload(flask_client, filename="a.wav", nickname="A", tags="sfx").get_json()["track"]
    b = _upload(flask_client, filename="b.wav", nickname="B", tags="meme").get_json()["track"]

    bad_mode = flask_client.post(
        "/api/tracks/bulk-tags",
        json={"trackIds": [a["id"]], "tags": ["x"], "mode": "merge"},
    )
    assert bad_mode.status_code == 400

    missing = flask_client.post(
        "/api/tracks/bulk-tags",
        json={"trackIds": [a["id"], "nope"], "tags": ["live"], "mode": "add"},
    )
    assert missing.status_code == 404
    listed = {t["id"]: t for t in flask_client.get("/api/tracks").get_json()["tracks"]}
    assert listed[a["id"]]["tags"] == ["sfx"]
    assert listed[b["id"]]["tags"] == ["meme"]

    added = flask_client.post(
        "/api/tracks/bulk-tags",
        json={"trackIds": [a["id"], b["id"]], "tags": ["live", "SFX"], "mode": "add"},
    )
    assert added.status_code == 200
    tracks = {t["id"]: t for t in added.get_json()["tracks"]}
    # Existing "sfx" spelling kept; "SFX" not duplicated; "live" appended.
    # RU: Старое написание "sfx" сохраняется; "SFX" не дублируется; "live" добавляется.
    assert tracks[a["id"]]["tags"] == ["sfx", "live"]
    assert tracks[b["id"]]["tags"] == ["meme", "live", "SFX"]

    replaced = flask_client.post(
        "/api/tracks/bulk-tags",
        json={"trackIds": [a["id"], b["id"]], "tags": ["pack"], "mode": "replace"},
    )
    assert replaced.status_code == 200
    assert replaced.get_json()["mode"] == "replace"
    for t in replaced.get_json()["tracks"]:
        assert t["tags"] == ["pack"]

    cleared = flask_client.post(
        "/api/tracks/bulk-tags",
        json={"trackIds": [a["id"]], "tags": [], "mode": "replace"},
    )
    assert cleared.status_code == 200
    assert cleared.get_json()["tracks"][0]["tags"] == []


def test_multi_select_ui_contract(flask_client):
    """Index exposes library multi-select bar wired to batch enqueue + bulk tags.
    RU: Главная показывает панель multi-select, связанную с batch enqueue + bulk tags.

    Contract: selection bar ids, checkbox data-act, API paths, and mode strings.
    RU: Контракт: id панели выбора, data-act checkbox, пути API и строки mode.
    """
    html = flask_client.get("/").data.decode("utf-8")
    assert 'id="selection-bar"' in html
    assert 'id="btn-enqueue-selected"' in html
    assert 'id="btn-add-tags-selected"' in html
    assert 'id="btn-replace-tags-selected"' in html
    assert 'id="btn-select-all-visible"' in html
    assert 'id="btn-clear-selection"' in html
    assert 'data-act="select"' in html
    assert "/api/queue/batch" in html
    assert "/api/tracks/bulk-tags" in html
    assert 'bulkTagsSelected("add")' in html
    assert 'bulkTagsSelected("replace")' in html
    assert "JSON.stringify({ trackIds, tags, mode })" in html
    assert "selectedTrackIds" in html
    assert "enqueueSelectedTracks" in html
    assert "bulkTagsSelected" in html
    assert "В очередь" in html
    assert "Добавить теги" in html
    assert "Заменить теги" in html


def test_tracks_pagination_ui_contract(flask_client):
    """Index library toolbar wires optional page/limit with All / 25 / 50 / 100 (SOU-54).
    RU: Панель библиотеки на главной шлёт опциональные page/limit: Все / 25 / 50 / 100 (SOU-54).

    Contract: page-size select (All omits params), prev/next ids, helpers, reset to page 1.
    RU: Контракт: select размера (Все без params), id prev/next, хелперы, сброс на страницу 1.
    """
    html = flask_client.get("/").data.decode("utf-8")
    assert 'id="track-page-size"' in html
    assert 'id="track-page-meta"' in html
    assert 'id="btn-tracks-prev"' in html
    assert 'id="btn-tracks-next"' in html
    assert 'id="library-page-row"' in html
    assert '<option value="all" selected>Все</option>' in html
    assert '<option value="25">25</option>' in html
    assert '<option value="50">50</option>' in html
    assert '<option value="100">100</option>' in html
    # No page size above API max 100.
    # RU: Нет размера страницы выше API max 100.
    assert 'value="200"' not in html
    assert "function selectedPageLimit" in html
    assert "function renderTracksPagination" in html
    assert 'params.set("page"' in html
    assert 'params.set("limit"' in html
    assert "Math.min(100," in html
    # Filter / sort / page-size change resets to page 1.
    # RU: Смена фильтра / сортировки / размера сбрасывает на страницу 1.
    assert html.count("tracksPage = 1") >= 3
    assert "На странице" in html
    assert "← Назад" in html
    assert "Вперёд →" in html


def test_queue_random_empty_library(flask_client):
    """POST /api/queue/random returns 404 when the library has no tracks.
    RU: POST /api/queue/random возвращает 404, если в библиотеке нет треков.

    Covers the empty-library guard: exact error text, no `item`, queue unchanged.
    RU: Покрывает защиту пустой библиотеки: точный текст ошибки, нет `item`, очередь без изменений.
    """
    # Preconditions: fresh test DB has zero tracks and an empty play queue.
    # RU: Предусловия: чистая тестовая БД без треков и с пустой очередью.
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []
    assert flask_client.get("/api/queue").get_json()["queue"] == []

    res = flask_client.post("/api/queue/random", json={})
    assert res.status_code == 404
    body = res.get_json()
    assert body["ok"] is False
    assert body["error"] == "Library is empty"
    assert "item" not in body
    # Failed pick must not leave a phantom queue row.
    # RU: Неудачный выбор не должен оставлять фантомную строку в очереди.
    snap = flask_client.get("/api/queue").get_json()
    assert snap["queue"] == []
    assert snap["nowPlaying"] is None

    # Body-less POST is the same path the UI uses (`body: "{}"` / empty JSON).
    # RU: POST без тела — тот же путь, что использует UI (`body: "{}"` / пустой JSON).
    again = flask_client.post("/api/queue/random")
    assert again.status_code == 404
    assert again.get_json()["error"] == "Library is empty"


def test_queue_random_happy_path_single_track(flask_client):
    """Happy path: sole library track is enqueued like POST /api/queue.
    RU: Happy path: единственный трек библиотеки ставится в очередь как POST /api/queue.

    With one track, random.choice has only one option — no monkeypatch needed.
    Asserts response shape parity with a normal enqueue of the same trackId.
    RU: С одним треком у random.choice один вариант — monkeypatch не нужен.
    Проверяет совпадение формы ответа с обычным enqueue того же trackId.
    """
    track = _upload(flask_client, nickname="Solo", tags="sfx").get_json()["track"]

    random_res = flask_client.post("/api/queue/random", json={})
    assert random_res.status_code == 201
    random_body = random_res.get_json()
    assert random_body["ok"] is True
    assert random_body["nowPlaying"] is None
    assert len(random_body["queue"]) == 1

    item = random_body["item"]
    assert item["trackId"] == track["id"]
    assert item["title"] == "Solo"
    assert item["filename"] == track["filename"]
    assert item["path"] == track["path"]
    assert item["url"] == track["url"]
    assert item["volume"] == 1.0
    assert item["itemId"]
    assert random_body["queue"][0]["itemId"] == item["itemId"]

    # Clear and compare field-for-field with the normal enqueue endpoint.
    # RU: Очищаем и сравниваем поля один-к-одному с обычным эндпоинтом enqueue.
    flask_client.post("/api/queue/clear")
    normal = flask_client.post("/api/queue", json={"trackId": track["id"]})
    assert normal.status_code == 201
    normal_item = normal.get_json()["item"]
    for key in ("trackId", "title", "filename", "path", "url", "volume"):
        assert item[key] == normal_item[key]


def test_queue_random_enqueues_uniform_choice(flask_client, monkeypatch):
    """Happy path (multi): POST /api/queue/random uses random.choice(list_tracks()).
    RU: Happy path (несколько): POST /api/queue/random использует random.choice(list_tracks()).

    Monkeypatches random.choice so CI asserts the exact picked trackId/title/volume
    and that the choice sequence contains every library id.
    RU: Патчит random.choice, чтобы CI проверял точные trackId/title/volume
    и что в sequence выбора есть каждый id библиотеки.
    """
    a = _upload(flask_client, nickname="A").get_json()["track"]
    b = _upload(flask_client, nickname="B").get_json()["track"]
    ids = {a["id"], b["id"]}
    seen_seqs: list[list[str]] = []

    def _pick_second(seq):
        """Record ids passed to choice, then return the second track.
        RU: Запоминает id, переданные в choice, затем возвращает второй трек.
        """
        seen_seqs.append([t["id"] for t in seq])
        return seq[1]

    # Force the second library track so the pick is deterministic in CI.
    # RU: Фиксируем второй трек библиотеки, чтобы выбор был детерминированным в CI.
    monkeypatch.setattr("app.random.choice", _pick_second)

    res = flask_client.post("/api/queue/random", json={})
    assert res.status_code == 201
    body = res.get_json()
    assert body["ok"] is True
    item = body["item"]
    assert item["trackId"] == b["id"]
    assert item["title"] == "B"
    assert item["volume"] == 1.0
    assert item["trackId"] in ids
    assert len(body["queue"]) == 1
    assert body["queue"][0]["itemId"] == item["itemId"]
    assert body["nowPlaying"] is None
    # choice must see the full library (order follows list_tracks / idx).
    # RU: choice должен видеть всю библиотеку (порядок как у list_tracks / idx).
    assert len(seen_seqs) == 1
    assert set(seen_seqs[0]) == ids

    # A second random enqueue appends another item (same path as POST /api/queue).
    # RU: Повторный random enqueue добавляет ещё один элемент (тот же путь, что POST /api/queue).
    def _pick_first(seq):
        """Return the first track for a deterministic second enqueue.
        RU: Возвращает первый трек для детерминированного второго enqueue.
        """
        return seq[0]

    monkeypatch.setattr("app.random.choice", _pick_first)
    again = flask_client.post("/api/queue/random")
    assert again.status_code == 201
    assert len(again.get_json()["queue"]) == 2
    assert again.get_json()["queue"][1]["trackId"] == a["id"]


def test_queue_random_button_in_index(flask_client):
    """Queue panel exposes «Случайный» wired to POST /api/queue/random.
    RU: Панель очереди показывает «Случайный», привязанный к POST /api/queue/random.

    Contract: button id, RU label, EN title tooltip, fetch path, and tags from filter chips.
    RU: Контракт: id кнопки, RU-подпись, EN title, путь fetch и теги из чипов фильтра.
    """
    html = flask_client.get("/").data.decode("utf-8")
    assert 'id="btn-random"' in html
    assert "Случайный" in html
    assert 'title="Random"' in html
    assert '/api/queue/random' in html
    # Random must send selectedFilterTags when a library tag filter is active.
    # RU: Random должен слать selectedFilterTags, когда активен фильтр тегов библиотеки.
    assert "selectedFilterTags" in html
    assert 'JSON.stringify({ tags: selectedFilterTags.slice() })' in html


def test_queue_random_respects_tag_filter(flask_client, monkeypatch):
    """POST /api/queue/random OR-filters the pool by tags (JSON body or query).
    RU: POST /api/queue/random OR-фильтрует пул по тегам (JSON-тело или query).
    """
    sfx = _upload(flask_client, filename="sfx.wav", nickname="Sfx", tags="sfx").get_json()["track"]
    meme = _upload(flask_client, filename="meme.wav", nickname="Meme", tags="meme").get_json()["track"]
    both = _upload(flask_client, filename="both.wav", nickname="Both", tags="sfx, meme").get_json()["track"]

    seen: list[list[str]] = []

    def _pick_first(seq):
        """Record pool ids, return the first candidate.
        RU: Запоминает id пула, возвращает первого кандидата.
        """
        seen.append([t["id"] for t in seq])
        return seq[0]

    monkeypatch.setattr("app.random.choice", _pick_first)

    res = flask_client.post("/api/queue/random", json={"tags": ["sfx"]})
    assert res.status_code == 201
    body = res.get_json()
    assert body["filterTags"] == ["sfx"]
    assert body["item"]["trackId"] == sfx["id"]
    assert set(seen[0]) == {sfx["id"], both["id"]}

    # No match → 404 with filter-specific message (library itself is not empty).
    # RU: Нет совпадений → 404 с сообщением про фильтр (библиотека сама не пуста).
    miss = flask_client.post("/api/queue/random", json={"tags": ["missing"]})
    assert miss.status_code == 404
    assert miss.get_json()["error"] == "No tracks match the selected tags"

    # Query param path (smoke / curl): same OR filter.
    # RU: Путь через query (smoke / curl): тот же OR-фильтр.
    seen.clear()
    via_q = flask_client.post("/api/queue/random?tag=meme")
    assert via_q.status_code == 201
    assert set(seen[0]) == {meme["id"], both["id"]}
    assert via_q.get_json()["filterTags"] == ["meme"]
    assert via_q.get_json()["item"]["trackId"] == meme["id"]


def test_delete_track_removes_from_queue(flask_client):
    """Deleting a library track also removes it from the play queue.
    RU: Удаление трека библиотеки также убирает его из очереди воспроизведения.
    """
    track = _upload(flask_client).get_json()["track"]
    flask_client.post("/api/queue", json={"trackId": track["id"]})
    flask_client.delete(f"/api/tracks/{track['id']}")
    assert flask_client.get("/api/queue").get_json()["queue"] == []


def test_delete_non_current_track_does_not_release(flask_client, monkeypatch):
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
    release = MagicMock(return_value={"ok": True})
    monkeypatch.setattr(app_module.bot, "release_current_for_delete", release)
    monkeypatch.setattr(app_module.bot, "nudge_playback", MagicMock())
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
    assert release.call_count == 0
    assert app_module.queue.snapshot()["nowPlaying"]["trackId"] == current["id"]


def test_delete_current_playing_track_releases(flask_client, monkeypatch):
    """Deleting the currently playing track should call release_current_for_delete.
    RU: Удаление текущего играющего трека должно вызывать release_current_for_delete.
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

    def _release(track_id: str):
        """Simulate release clearing nowPlaying for the deleted id.
        RU: Симулирует release, сбрасывающий nowPlaying для удаляемого id.
        """
        app_module.queue.remove_track(track_id)
        return {"ok": True}

    release = MagicMock(side_effect=_release)
    monkeypatch.setattr(app_module.bot, "release_current_for_delete", release)
    monkeypatch.setattr(app_module.bot, "nudge_playback", MagicMock())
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
    assert release.call_count == 1
    assert release.call_args.args[0] == track["id"]
    assert app_module.queue.snapshot()["nowPlaying"] is None


def test_delete_current_paused_track_releases(flask_client, monkeypatch):
    """Deleting the current paused track should also call release_current_for_delete.
    RU: Удаление текущего трека на паузе тоже должно вызвать release_current_for_delete.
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

    def _release(track_id: str):
        """Simulate release clearing nowPlaying for a paused current track.
        RU: Симулирует release, сбрасывающий nowPlaying для текущего трека на паузе.
        """
        app_module.queue.remove_track(track_id)
        return {"ok": True}

    release = MagicMock(side_effect=_release)
    monkeypatch.setattr(app_module.bot, "release_current_for_delete", release)
    monkeypatch.setattr(app_module.bot, "nudge_playback", MagicMock())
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
    assert release.call_count == 1
    assert app_module.queue.snapshot()["nowPlaying"] is None


def test_delete_unlink_failure_returns_json_error(flask_client, monkeypatch):
    """Bug 1: API delete returns JSON {"ok": false, "error": ...} on PermissionError (not HTML 500).
    RU: Баг 1: API delete возвращает JSON {"ok": false, "error": ...} при PermissionError (не HTML 500).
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

    res = flask_client.delete(f"/api/tracks/{track_id}")
    assert res.status_code == 409
    body = res.get_json()
    assert body["ok"] is False
    assert "busy" in body["error"].lower()

    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert any(t["id"] == track_id for t in listed)
    assert Path(track["path"]).exists()


def test_delete_busy_non_current_preserves_queue(flask_client, monkeypatch):
    """Regression: unlink-before-remove for non-current tracks.

    Why: previously DELETE called queue.remove_track before sounds.delete_track.
    A busy-file PermissionError (409) left the library row but wiped queue copies,
    so the UI showed a library track that was no longer queued.

    Checks: two queued copies of T; forced busy unlink → HTTP 409 JSON; both queue
    rows still present with trackId=T; library still lists T.
    RU: Регрессия: unlink до remove для не-текущих треков.

    Зачем: раньше DELETE вызывал queue.remove_track до sounds.delete_track.
    Busy-file PermissionError (409) оставлял строку в library, но сносил копии из
    queue — в UI трек был в библиотеке, но уже не в очереди.

    Проверяет: две копии T в queue; принудительный busy unlink → HTTP 409 JSON;
    обе строки queue на месте с trackId=T; library по-прежнему содержит T.
    """
    import app as app_module

    track = _upload(flask_client, nickname="Queued").get_json()["track"]
    flask_client.post("/api/queue", json={"trackId": track["id"]})
    flask_client.post("/api/queue", json={"trackId": track["id"]})
    assert len(flask_client.get("/api/queue").get_json()["queue"]) == 2

    def _locked_unlink(self, *args, **kwargs):
        """Simulate busy unlink for a queued (non-current) track.
        RU: Симулирует busy unlink для трека в очереди (не текущего).
        """
        raise PermissionError("file in use")

    monkeypatch.setattr(Path, "unlink", _locked_unlink)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    monkeypatch.setattr(app_module.bot, "nudge_playback", MagicMock())

    res = flask_client.delete(f"/api/tracks/{track['id']}")
    assert res.status_code == 409
    snap = flask_client.get("/api/queue").get_json()
    assert len(snap["queue"]) == 2
    assert all(item["trackId"] == track["id"] for item in snap["queue"])


def test_delete_idle_nowplaying_still_releases(flask_client, monkeypatch):
    """Regression: release any connected current track, not only playing/paused.

    Why: between pop_next and voice.play (or after natural end before after clears
    nowPlaying) Discord status can be connected with playing=False and paused=False
    while nowPlaying still points at T. Skipping release raced FFmpeg and skipped
    the wait-for-after path.

    Checks: nowPlaying=T, status connected+idle; DELETE calls release_current_for_delete
    once; nowPlaying cleared; HTTP 200.
    RU: Регрессия: release для любого connected current, не только playing/paused.

    Зачем: между pop_next и voice.play (или после конца трека до очистки nowPlaying в
    after) Discord может быть connected при playing=False и paused=False, пока
    nowPlaying ещё указывает на T. Пропуск release гонялся с FFmpeg и миновал wait-for-after.

    Проверяет: nowPlaying=T, status connected+idle; DELETE один раз вызывает
    release_current_for_delete; nowPlaying сброшен; HTTP 200.
    """
    import app as app_module

    track = _upload(flask_client, nickname="IdleNP").get_json()["track"]
    app_module.queue.set_now_playing(
        {
            "itemId": "np1",
            "trackId": track["id"],
            "title": track["nickname"],
            "filename": track["filename"],
            "path": track["path"],
        }
    )

    def _release(track_id: str):
        """Simulate release for an idle current track.
        RU: Симулирует release для idle текущего трека.
        """
        app_module.queue.remove_track(track_id)
        return {"ok": True}

    release = MagicMock(side_effect=_release)
    monkeypatch.setattr(app_module.bot, "release_current_for_delete", release)
    monkeypatch.setattr(app_module.bot, "nudge_playback", MagicMock())
    monkeypatch.setattr(
        app_module.bot,
        "status",
        MagicMock(
            return_value={
                "connected": True,
                "playing": False,
                "paused": False,
            }
        ),
    )

    res = flask_client.delete(f"/api/tracks/{track['id']}")
    assert res.status_code == 200
    assert release.call_count == 1
    assert app_module.queue.snapshot()["nowPlaying"] is None


def test_delete_keeps_hold_during_unlink_then_nudge_clears(flask_client, monkeypatch):
    """Regression: delete-hold spans unlink; nudge_playback clears it afterward.

    Why: if _hold_advance dropped at the end of release, a concurrent enqueue could
    re-open the same file while Flask was still unlinking → Windows 409 / play-under-delete.
    Hold must stay True through sounds.delete_track and only clear in the finally nudge.

    Checks: during delete_track, bot._hold_advance is True; after DELETE returns,
    nudge has cleared hold to False; HTTP 200.
    RU: Регрессия: delete-hold перекрывает unlink; nudge_playback снимает его после.

    Зачем: если _hold_advance сбрасывался в конце release, concurrent enqueue мог снова
    открыть тот же файл, пока Flask ещё делал unlink → Windows 409 / play-under-delete.
    Hold должен оставаться True через sounds.delete_track и сниматься только в finally-nudge.

    Проверяет: во время delete_track bot._hold_advance == True; после DELETE nudge
    снял hold в False; HTTP 200.
    """
    import app as app_module

    track = _upload(flask_client, nickname="HoldWin").get_json()["track"]
    track_id = track["id"]
    app_module.queue.set_now_playing(
        {
            "itemId": "np1",
            "trackId": track_id,
            "title": track["nickname"],
            "filename": track["filename"],
            "path": track["path"],
        }
    )

    hold_during_unlink: list[bool] = []
    real_delete = app_module.sounds.delete_track

    def _release(tid: str):
        """Simulate successful current release that leaves hold set for unlink.
        RU: Симулирует успешный release текущего с hold до unlink.
        """
        app_module.bot._hold_advance = True
        app_module.queue.remove_track(tid)
        return {"connected": True, "playing": False, "paused": False}

    def _delete(tid: str):
        """Capture hold flag at the moment unlink/delete runs.
        RU: Фиксирует hold в момент unlink/delete.
        """
        hold_during_unlink.append(app_module.bot._hold_advance)
        return real_delete(tid)

    def _nudge():
        """Clear hold the same way real nudge_playback does after unlink.
        RU: Снимает hold так же, как реальный nudge_playback после unlink.
        """
        app_module.bot._hold_advance = False

    monkeypatch.setattr(
        app_module.bot,
        "status",
        MagicMock(
            return_value={"connected": True, "playing": True, "paused": False}
        ),
    )
    monkeypatch.setattr(app_module.bot, "release_current_for_delete", _release)
    monkeypatch.setattr(app_module.sounds, "delete_track", _delete)
    monkeypatch.setattr(app_module.bot, "nudge_playback", _nudge)

    res = flask_client.delete(f"/api/tracks/{track_id}")
    assert res.status_code == 200
    assert hold_during_unlink == [True]
    assert app_module.bot._hold_advance is False


def test_delete_release_failure_fails_closed_no_unlink(flask_client, monkeypatch):
    """Release failure must return 503 and keep the library file (no unlink).
    RU: Ошибка release должна вернуть 503 и сохранить файл библиотеки (без unlink).
    """
    import app as app_module

    track = _upload(flask_client, nickname="Stuck").get_json()["track"]
    track_id = track["id"]
    app_module.queue.set_now_playing(
        {
            "itemId": "np1",
            "trackId": track_id,
            "title": track["nickname"],
            "filename": track["filename"],
            "path": track["path"],
        }
    )

    def _release(_track_id: str):
        """Simulate Discord release raising before FFmpeg releases the file.
        RU: Симулирует падение Discord release до отпускания файла FFmpeg.
        """
        raise RuntimeError("voice client hung")

    nudge = MagicMock()
    monkeypatch.setattr(
        app_module.bot,
        "status",
        MagicMock(
            return_value={"connected": True, "playing": True, "paused": False}
        ),
    )
    monkeypatch.setattr(app_module.bot, "release_current_for_delete", _release)
    monkeypatch.setattr(app_module.bot, "nudge_playback", nudge)

    res = flask_client.delete(f"/api/tracks/{track_id}")
    assert res.status_code == 503
    body = res.get_json()
    assert body["ok"] is False
    assert "release" in body["error"].lower()
    nudge.assert_not_called()

    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert any(t["id"] == track_id for t in listed)
    assert Path(track["path"]).exists()
    # nowPlaying left for the client to retry after a successful release later.
    # RU: nowPlaying остаётся — клиент может повторить после успешного release.
    assert app_module.queue.snapshot()["nowPlaying"]["trackId"] == track_id


def test_delete_nudge_after_release_even_if_unlink_busy(flask_client, monkeypatch):
    """After successful release, nudge must run even when unlink returns 409.
    RU: После успешного release nudge должен вызваться даже если unlink вернул 409.

    Prevents remaining queue items from staying idle after playback was stopped.
    RU: Не даёт оставшимся элементам очереди зависнуть после остановки playback.
    """
    import app as app_module

    track = _upload(flask_client, nickname="Busy").get_json()["track"]
    track_id = track["id"]
    app_module.queue.set_now_playing(
        {
            "itemId": "np1",
            "trackId": track_id,
            "title": track["nickname"],
            "filename": track["filename"],
            "path": track["path"],
        }
    )

    order: list[str] = []

    def _release(tid: str):
        """Record release and clear queue/nowPlaying for the deleted id.
        RU: Фиксирует release и очищает очередь/nowPlaying для удаляемого id.
        """
        order.append("release")
        app_module.queue.remove_track(tid)
        return {"connected": True, "playing": False, "paused": False}

    def _locked_unlink(self, *args, **kwargs):
        """Keep the file locked so delete_track raises SoundManagerError 409.
        RU: Держит файл заблокированным, чтобы delete_track бросил SoundManagerError 409.
        """
        order.append("unlink")
        raise PermissionError("file in use")

    def _nudge():
        """Record nudge that must still run after the busy unlink failure.
        RU: Фиксирует nudge, который всё равно должен выполниться после busy unlink.
        """
        order.append("nudge")

    monkeypatch.setattr(Path, "unlink", _locked_unlink)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    monkeypatch.setattr(
        app_module.bot,
        "status",
        MagicMock(
            return_value={"connected": True, "playing": True, "paused": False}
        ),
    )
    monkeypatch.setattr(app_module.bot, "release_current_for_delete", _release)
    monkeypatch.setattr(app_module.bot, "nudge_playback", _nudge)

    res = flask_client.delete(f"/api/tracks/{track_id}")
    assert res.status_code == 409
    body = res.get_json()
    assert body["ok"] is False
    assert "busy" in body["error"].lower()
    assert order == ["release", "unlink", "unlink", "nudge"]  # retry then nudge
    assert Path(track["path"]).exists()
    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert any(t["id"] == track_id for t in listed)


def test_rename_updates_queue_and_now_playing_titles(flask_client):
    """Bug 3: renaming a track refreshes title snapshots in queue and nowPlaying.
    RU: Баг 3: переименование трека обновляет снимки title в очереди и nowPlaying.
    """
    import app as app_module

    track = _upload(flask_client, nickname="OldName").get_json()["track"]
    flask_client.post("/api/queue", json={"trackId": track["id"]})
    app_module.queue.set_now_playing(
        {
            "itemId": "np1",
            "trackId": track["id"],
            "title": "OldName",
            "filename": track["filename"],
            "path": track["path"],
            "volume": 1.0,
        }
    )

    renamed = flask_client.patch(
        f"/api/tracks/{track['id']}",
        json={"nickname": "NewName"},
    )
    assert renamed.status_code == 200
    assert renamed.get_json()["track"]["nickname"] == "NewName"

    snap = flask_client.get("/api/queue").get_json()
    assert snap["nowPlaying"]["title"] == "NewName"
    assert snap["queue"][0]["title"] == "NewName"


def test_patch_volume_updates_queue_snapshot(flask_client):
    """PATCH volume refreshes volume on queued items and library track.
    RU: PATCH volume обновляет громкость у элементов очереди и трека библиотеки.
    """
    track = _upload(flask_client, nickname="Loud").get_json()["track"]
    flask_client.post("/api/queue", json={"trackId": track["id"]})

    patched = flask_client.patch(
        f"/api/tracks/{track['id']}",
        json={"volume": 1.75},
    )
    assert patched.status_code == 200
    assert patched.get_json()["track"]["volume"] == pytest.approx(1.75)

    snap = flask_client.get("/api/queue").get_json()
    assert snap["queue"][0]["volume"] == pytest.approx(1.75)
    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert listed[0]["volume"] == pytest.approx(1.75)


def test_delete_current_track_releases_before_unlink(flask_client, monkeypatch):
    """Bug 4: deleting the current track must release (wait) before sounds.delete_track.
    RU: Баг 4: удаление текущего трека должно сделать release (с ожиданием) до delete_track.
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

    order: list[str] = []
    real_delete = app_module.sounds.delete_track

    def _release(track_id: str):
        """Record release ordering relative to delete_track and clear queue.
        RU: Фиксирует порядок release относительно delete_track и очищает очередь.
        """
        order.append("release")
        app_module.queue.remove_track(track_id)
        return {"connected": True, "playing": False, "paused": False}

    def _delete(track_id: str):
        """Wrap delete_track to record ordering relative to release.
        RU: Оборачивает delete_track, чтобы зафиксировать порядок относительно release.
        """
        order.append("delete")
        return real_delete(track_id)

    def _nudge():
        """Record post-unlink playback nudge.
        RU: Фиксирует nudge воспроизведения после unlink.
        """
        order.append("nudge")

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
    monkeypatch.setattr(app_module.bot, "release_current_for_delete", _release)
    monkeypatch.setattr(app_module.bot, "nudge_playback", _nudge)
    monkeypatch.setattr(app_module.sounds, "delete_track", _delete)

    res = flask_client.delete(f"/api/tracks/{track['id']}")
    assert res.status_code == 200
    assert order == ["release", "delete", "nudge"]
    assert flask_client.get("/api/queue").get_json()["nowPlaying"] is None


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
    # Idle: both top-level and discord.progress stay null for pollers.
    # RU: Idle: и top-level, и discord.progress остаются null для опроса.
    assert data["progress"] is None
    assert data["discord"]["progress"] is None


def test_queue_and_discord_status_expose_now_playing_progress(flask_client, monkeypatch):
    """Queue + Discord status APIs expose elapsed/total once timing is stamped.
    RU: API очереди и Discord status отдают elapsed/total после штампа тайминга.
    """
    import app as app_module

    track = _upload(flask_client).get_json()["track"]
    app_module.queue.set_now_playing(
        {
            "itemId": "i1",
            "trackId": track["id"],
            "title": track["nickname"] or track["title"],
            "filename": track["filename"],
            "path": track["path"],
            "url": track["url"],
            "volume": 1.0,
        }
    )
    fixed_now = 1_700_000_050.0
    monkeypatch.setattr("queue_service.time.time", lambda: fixed_now)
    assert app_module.queue.set_now_playing_timing(
        duration_sec=200.0,
        started_at=fixed_now - 33.0,
    )

    q = flask_client.get("/api/queue").get_json()
    assert q["nowPlaying"]["elapsedSec"] == pytest.approx(33.0)
    assert q["nowPlaying"]["durationSec"] == 200.0
    assert q["progress"]["elapsedSec"] == pytest.approx(33.0)
    assert q["progress"]["durationSec"] == 200.0
    assert q["progress"]["trackId"] == track["id"]

    status = flask_client.get("/api/discord/status").get_json()
    assert status["progress"]["durationSec"] == 200.0
    assert status["discord"]["progress"]["elapsedSec"] == pytest.approx(33.0)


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


def test_discord_status_includes_self_deaf(flask_client):
    """GET /api/discord/status exposes selfDeaf (default True; not mute) — SOU-28.
    RU: GET /api/discord/status отдаёт selfDeaf (по умолчанию True; не mute) — SOU-28.
    """
    res = flask_client.get("/api/discord/status")
    assert res.status_code == 200
    assert res.get_json()["discord"]["selfDeaf"] is True


def test_discord_self_deaf_api_without_token(flask_client):
    """POST /api/discord/self-deaf remembers preference when bot is disabled.
    RU: POST /api/discord/self-deaf запоминает предпочтение при выключенном боте.
    """
    missing = flask_client.post("/api/discord/self-deaf", json={})
    assert missing.status_code == 400
    assert "selfDeaf" in missing.get_json()["error"]

    bad_type = flask_client.post("/api/discord/self-deaf", json={"selfDeaf": "yes"})
    assert bad_type.status_code == 400

    off = flask_client.post("/api/discord/self-deaf", json={"selfDeaf": False})
    assert off.status_code == 200
    body = off.get_json()
    assert body["ok"] is True
    assert body["discord"]["selfDeaf"] is False

    # snake_case body alias
    # RU: алиас тела в snake_case
    on = flask_client.post("/api/discord/self-deaf", json={"self_deaf": True})
    assert on.status_code == 200
    assert on.get_json()["discord"]["selfDeaf"] is True

    status = flask_client.get("/api/discord/status").get_json()
    assert status["discord"]["selfDeaf"] is True


def test_index_has_self_deaf_toggle(flask_client):
    """Index HTML exposes the self-deaf checkbox and API wiring (not mute).
    RU: index HTML содержит checkbox self-deaf и привязку к API (не mute).
    """
    html = flask_client.get("/").get_data(as_text=True)
    assert 'id="self-deaf"' in html
    assert "/api/discord/self-deaf" in html
    assert "selfDeaf" in html
    # Must not wire a self-mute control/API in this feature (comments may mention mute).
    # RU: Не должно быть self-mute контрола/API в этой фиче (в комментариях mute можно упоминать).
    assert 'id="self-mute"' not in html
    assert "/api/discord/self-mute" not in html
    assert "selfMute" not in html
