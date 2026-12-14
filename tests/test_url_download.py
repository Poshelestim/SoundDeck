"""Link → audio track (SOU-27). Hermetic: yt-dlp is mocked, no network.
RU: Ссылка → аудиотрек (SOU-27). Герметично: yt-dlp замокан, без сети.
"""

from __future__ import annotations

import hashlib
import io
import re
import socket
import subprocess
from pathlib import Path

import pytest

from sound_manager import SoundManager, SoundManagerError
from tests.helpers import make_wav_bytes
from url_download import (
    DEFAULT_URL_MAX_BYTES,
    DEFAULT_URL_MAX_DURATION_SECONDS,
    DEFAULT_URL_TIMEOUT_SECONDS,
    FAILED_ERROR_RU,
    FFMPEG_ERROR_RU,
    INVALID_URL_ERROR_RU,
    MAX_URL_DURATION_SECONDS,
    NO_AUDIO_ERROR_RU,
    TIMEOUT_ERROR_RU,
    UNAVAILABLE_ERROR_RU,
    build_ytdlp_command,
    duration_error_message,
    effective_max_bytes,
    ingest_url_as_track,
    normalize_http_url,
    resolve_url_max_bytes,
    resolve_url_max_duration_seconds,
    resolve_url_timeout_seconds,
    run_ytdlp,
    scrub_incomplete_downloads,
    size_error_message,
)

_URL = "https://example.com/watch?v=abc&list=should-not-split"


@pytest.fixture(autouse=True)
def _block_network(monkeypatch):
    """Fail the test if URL ingest opens a socket.
    RU: Роняет тест, если загрузка по ссылке открывает сокет.
    """

    def _blocked(*_args, **_kwargs):
        raise AssertionError("URL download tests must not use the network")

    monkeypatch.setattr(socket, "getaddrinfo", _blocked)
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)


def _install_runner(monkeypatch, runner, *, probed=None):
    """Replace yt-dlp and duration probe. ``probed`` None skips the duration cap.
    RU: Подменяет yt-dlp и probe длительности. ``probed`` None — без потолка по probe.
    """
    monkeypatch.setattr("url_download.run_ytdlp", runner)
    monkeypatch.setattr(
        "url_download.probe_duration_seconds",
        lambda *_args, **_kwargs: probed,
    )


def _completed(cmd, code=0, stdout="", stderr=""):
    """Build a finished process result without running anything.
    RU: Собирает результат завершённого процесса, ничего не запуская.
    """
    return subprocess.CompletedProcess(cmd, code, stdout, stderr)


def _post(client, url=_URL, **extra):
    """POST /api/tracks/from-url.
    RU: POST /api/tracks/from-url.
    """
    body = {"url": url, **extra}
    return client.post("/api/tracks/from-url", json=body)


def test_build_ytdlp_command_extracts_audio_without_keeping_video(tmp_path):
    """The argv is audio-only: ``-x``, mp3, no keep-video, no shell.
    RU: Argv только аудио: ``-x``, mp3, без keep-video, без shell.
    """
    cmd = build_ytdlp_command(
        _URL,
        tmp_path,
        max_bytes=1024,
        max_duration_seconds=90,
        socket_timeout=20,
    )
    assert "-x" in cmd
    assert "--audio-format" in cmd
    assert cmd[cmd.index("--audio-format") + 1] == "mp3"
    assert "--no-keep-video" in cmd
    assert "--keep-video" not in cmd
    assert "--ignore-config" in cmd
    assert "--no-playlist" in cmd
    assert "--max-filesize" in cmd
    assert cmd[cmd.index("--max-filesize") + 1] == "1024"
    assert "duration <=? 90" in cmd
    assert cmd[-1] == _URL
    assert cmd[1:3] == ["-m", "yt_dlp"]
    # home and temp both stay inside the work directory.
    # RU: home и temp оба остаются внутри рабочего каталога.
    home = cmd[cmd.index("--paths") + 1]
    assert home.startswith("home:")
    assert str(tmp_path.resolve()) in home


def test_resolve_url_caps_and_effective_bytes(monkeypatch):
    """URL caps are always finite; a positive upload cap can only shrink them.
    RU: Потолки ссылки всегда конечные; положительный потолок загрузки только уменьшает их.
    """
    monkeypatch.delenv("SOUNDDECK_URL_MAX_BYTES", raising=False)
    monkeypatch.delenv("SOUNDDECK_URL_MAX_DURATION_SECONDS", raising=False)
    monkeypatch.delenv("SOUNDDECK_URL_DOWNLOAD_TIMEOUT_SECONDS", raising=False)
    assert resolve_url_max_bytes() == DEFAULT_URL_MAX_BYTES
    assert resolve_url_max_bytes("-1") == DEFAULT_URL_MAX_BYTES
    assert resolve_url_max_bytes("0") == DEFAULT_URL_MAX_BYTES
    assert resolve_url_max_bytes("nope") == DEFAULT_URL_MAX_BYTES
    assert resolve_url_max_bytes("4096") == 4096
    assert resolve_url_max_duration_seconds() == DEFAULT_URL_MAX_DURATION_SECONDS
    assert resolve_url_max_duration_seconds("45") == 45
    assert resolve_url_max_duration_seconds("999999") == MAX_URL_DURATION_SECONDS
    assert resolve_url_timeout_seconds() == DEFAULT_URL_TIMEOUT_SECONDS
    assert resolve_url_timeout_seconds("30") == 30
    assert resolve_url_timeout_seconds("1") == 5
    # Unlimited uploads (-1) do not lift the URL byte cap.
    # RU: Безлимитная загрузка (-1) не снимает потолок байтов у ссылки.
    assert effective_max_bytes(-1, 1000) == 1000
    assert effective_max_bytes(80, 1000) == 80


def test_normalize_http_url_rejects_non_http():
    """Only http(s) URLs with a host are accepted.
    RU: Принимаются только http(s) URL с хостом.
    """
    assert normalize_http_url(f"  {_URL}  ") == _URL
    for bad in ("", "   ", "file:///etc/passwd", "ftp://example.com/a", "https://", "/tmp/a.mp4", "not a url"):
        with pytest.raises(SoundManagerError) as exc:
            normalize_http_url(bad)
        assert exc.value.code == "invalid_url"
        assert exc.value.message == INVALID_URL_ERROR_RU


def test_run_ytdlp_refuses_when_package_missing(monkeypatch):
    """Missing yt-dlp is a 503 and does not spawn a process.
    RU: Нет yt-dlp — 503, процесс не запускается.
    """
    monkeypatch.setattr("url_download.importlib.util.find_spec", lambda _name: None)

    def _boom(*_args, **_kwargs):
        raise AssertionError("subprocess.run should not be called")

    monkeypatch.setattr("url_download.subprocess.run", _boom)
    with pytest.raises(SoundManagerError) as exc:
        run_ytdlp(["yt-dlp", "-x"], timeout=5, cwd=".")
    assert exc.value.status_code == 503
    assert exc.value.code == "downloader_unavailable"
    assert exc.value.message == UNAVAILABLE_ERROR_RU


def test_scrub_incomplete_downloads_removes_video_workdir_only(tmp_path):
    """Startup scrub deletes ``.ytdlp-*`` dirs and leaves other names alone.
    RU: Зачистка на старте удаляет каталоги ``.ytdlp-*`` и не трогает остальные имена.
    """
    leftover = tmp_path / ".ytdlp-dead"
    leftover.mkdir()
    (leftover / "clip.mp4").write_bytes(b"video")
    other = tmp_path / "notes"
    other.mkdir()
    (other / "keep.txt").write_text("ok", encoding="utf-8")
    removed = scrub_incomplete_downloads(tmp_path)
    assert removed == [".ytdlp-dead"]
    assert not leftover.exists()
    assert (other / "keep.txt").is_file()


def test_create_app_scrubs_leftover_download_dir(tmp_library):
    """create_app drops a killed download's video directory.
    RU: create_app убирает каталог с видео от убитого скачивания.
    """
    import app as app_module

    upload_dir, db_path, backgrounds_dir = tmp_library
    leftover = upload_dir / ".ytdlp-killed"
    leftover.mkdir()
    (leftover / "video.mp4").write_bytes(b"video-bytes")
    app_module.create_app(
        upload_dir=upload_dir,
        db_path=db_path,
        backgrounds_dir=backgrounds_dir,
        start_bot=False,
    )
    assert not leftover.exists()
    assert list(upload_dir.rglob("*.mp4")) == []


def test_from_url_registers_like_upload_and_drops_video(flask_client, monkeypatch):
    """Extracted audio is stored like a normal upload; the video file is not.
    RU: Извлечённое аудио хранится как обычная загрузка; видеофайл не хранится.

    Final object is ``uploads/<uuid>.mp3`` via ``add_track``: same track keys,
    SHA-256 ``contentHash``, tags, nickname, volume. The ``.ytdlp-*`` directory
    and the ``.mp4`` are gone. Identical bytes uploaded as a file are a duplicate.
    RU: Итог — ``uploads/<uuid>.mp3`` через ``add_track``: те же ключи трека,
    SHA-256 ``contentHash``, теги, никнейм, volume. Каталог ``.ytdlp-*`` и
    ``.mp4`` удалены. Те же байты, загруженные файлом, — дубль.
    """
    import app as app_module

    audio = make_wav_bytes(seed="link-clip")
    seen = {}

    def _runner(cmd, *, timeout, cwd):
        seen["cmd"] = list(cmd)
        seen["timeout"] = timeout
        seen["cwd"] = Path(cwd)
        root = Path(cwd)
        (root / "clip.mp4").write_bytes(b"this-is-video")
        (root / "My Title.mp3").write_bytes(audio)
        (root / "My Title.mp3.part").write_bytes(b"partial")
        return _completed(cmd)

    _install_runner(monkeypatch, _runner)
    res = _post(flask_client, nickname="Clip", tags="meme, sfx")
    assert res.status_code == 201
    track = res.get_json()["track"]
    assert track["nickname"] == "Clip"
    assert track["tags"] == ["meme", "sfx"]
    assert track["originalName"] == "My Title.mp3"
    assert track["contentHash"] == hashlib.sha256(audio).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{32}\.mp3", track["filename"])
    stored = Path(track["path"])
    assert stored.parent == app_module.UPLOAD_DIR
    assert stored.name == track["filename"]
    assert stored.read_bytes() == audio
    assert b"this-is-video" not in stored.read_bytes()
    assert list(app_module.UPLOAD_DIR.glob(".ytdlp-*")) == []
    assert list(app_module.UPLOAD_DIR.rglob("*.mp4")) == []
    assert list(app_module.UPLOAD_DIR.rglob("*.part")) == []
    assert "-x" in seen["cmd"]
    assert "--no-keep-video" in seen["cmd"]
    assert seen["cmd"][-1] == _URL
    assert seen["cwd"].is_absolute()
    assert not seen["cwd"].exists()

    uploaded = flask_client.post(
        "/api/tracks",
        data={
            "file": (io.BytesIO(audio), "same.wav"),
            "nickname": "Same",
        },
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 409
    body = uploaded.get_json()
    assert body["code"] == "duplicate_track"
    assert body["existingTrack"]["id"] == track["id"]
    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert [item["id"] for item in listed] == [track["id"]]
    # Same response shape as a file upload.
    # RU: Та же форма ответа, что у загрузки файла.
    other = make_wav_bytes(seed="other-file")
    file_res = flask_client.post(
        "/api/tracks",
        data={
            "file": (io.BytesIO(other), "other.wav"),
            "nickname": "Other",
        },
        content_type="multipart/form-data",
    )
    assert file_res.status_code == 201
    assert set(file_res.get_json()["track"]) == set(track)


def test_from_url_nickname_falls_back_to_title_and_list_tags(flask_client, monkeypatch):
    """Omitted nickname uses the extracted filename stem; tags accept a JSON list.
    RU: Без никнейма берётся stem имени файла; теги принимают JSON-список.
    """
    audio = make_wav_bytes(seed="title-nick")

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "Hello Clip.mp3").write_bytes(audio)
        return _completed(cmd)

    _install_runner(monkeypatch, _runner)
    res = _post(flask_client, tags=["alpha", " beta "])
    assert res.status_code == 201
    track = res.get_json()["track"]
    assert track["nickname"] == "Hello Clip"
    assert track["originalName"] == "Hello Clip.mp3"
    assert track["tags"] == ["alpha", "beta"]


def test_from_url_uses_global_auto_loudness(flask_client, monkeypatch):
    """Registration goes through add_track, so global auto-loudness sets volume.
    RU: Регистрация идёт через add_track, поэтому глобальная автогромкость ставит volume.
    """
    audio = make_wav_bytes(seed="loud")

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "loud.mp3").write_bytes(audio)
        return _completed(cmd)

    def _suggest(path, _target):
        import app as app_module

        assert Path(path).is_file()
        assert Path(path).suffix == ".mp3"
        assert Path(path).parent == app_module.UPLOAD_DIR
        return 0.5

    _install_runner(monkeypatch, _runner)
    monkeypatch.setattr("loudness.suggest_volume_for_file", _suggest)
    res = _post(flask_client, nickname="Loud")
    assert res.status_code == 201
    assert res.get_json()["track"]["volume"] == 0.5


def test_from_url_invalid_url_does_not_call_downloader(flask_client, monkeypatch):
    """Bad URLs never start yt-dlp and do not create a work directory.
    RU: Плохие URL не запускают yt-dlp и не создают рабочий каталог.
    """
    import app as app_module

    def _runner(*_args, **_kwargs):
        raise AssertionError("downloader should not run")

    _install_runner(monkeypatch, _runner)
    for url in ("", "file:///etc/passwd", "not-a-url", "ftp://example.com/a.mp3"):
        res = _post(flask_client, url=url)
        assert res.status_code == 400
        body = res.get_json()
        assert body["code"] == "invalid_url"
        assert body["error"] == INVALID_URL_ERROR_RU
    assert list(app_module.UPLOAD_DIR.glob(".ytdlp-*")) == []
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []


def test_from_url_disk_guard_skips_download(flask_client, monkeypatch):
    """Low free space is 507 before yt-dlp runs, same as a file upload.
    RU: Мало места — 507 до запуска yt-dlp, как у загрузки файла.
    """
    import app as app_module
    from collections import namedtuple

    def _runner(*_args, **_kwargs):
        raise AssertionError("downloader should not run")

    _install_runner(monkeypatch, _runner)
    Usage = namedtuple("Usage", "total used free")
    low = Usage(total=10 * 1024 ** 3, used=9 * 1024 ** 3, free=512 * 1024 ** 2)
    monkeypatch.setattr(app_module.shutil, "disk_usage", lambda _path: low)
    res = _post(flask_client, nickname="Blocked")
    assert res.status_code == 507
    body = res.get_json()
    assert body["code"] == "insufficient_disk"
    assert body["error"] == app_module.INSUFFICIENT_DISK_ERROR_RU
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []


def test_from_url_timeout_deletes_partial_video(flask_client, monkeypatch):
    """A hung yt-dlp returns a timeout error and leaves no video behind.
    RU: Зависший yt-dlp даёт ошибку таймаута и не оставляет видео.
    """
    import app as app_module

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "partial.mp4").write_bytes(b"video")
        raise subprocess.TimeoutExpired(cmd, timeout)

    _install_runner(monkeypatch, _runner)
    res = _post(flask_client)
    assert res.status_code == 408
    body = res.get_json()
    assert body["code"] == "download_timeout"
    assert body["error"] == TIMEOUT_ERROR_RU
    assert list(app_module.UPLOAD_DIR.rglob("*")) == []
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []


@pytest.mark.parametrize(
    ("stderr", "code", "message"),
    [
        ("ERROR: Unable to download webpage: HTTP Error 403", "download_failed", FAILED_ERROR_RU),
        ("ERROR: Requested format is not available", "no_audio", NO_AUDIO_ERROR_RU),
        (
            "ERROR: Postprocessing: ffprobe and ffmpeg not found. Please install",
            "extractor_unavailable",
            FFMPEG_ERROR_RU,
        ),
        (
            "File is larger than max-filesize (999 bytes > 50 bytes). Aborting.",
            "download_too_large",
            None,
        ),
    ],
)
def test_from_url_site_failures_are_clear_and_keep_no_video(
    flask_client, monkeypatch, stderr, code, message
):
    """Site / extractor failures return a Russian error and delete leftovers.
    RU: Сбои сайта / извлечения возвращают русскую ошибку и удаляют остатки.
    """
    import app as app_module

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "only.mp4").write_bytes(b"video-only")
        return _completed(cmd, code=1, stderr=stderr)

    _install_runner(monkeypatch, _runner)
    res = _post(flask_client)
    expected_status = 503 if code == "extractor_unavailable" else 400
    assert res.status_code == expected_status
    body = res.get_json()
    assert body["code"] == code
    if message is not None:
        assert body["error"] == message
    else:
        assert body["error"] == size_error_message(DEFAULT_URL_MAX_BYTES)
    assert stderr not in body["error"]
    assert list(app_module.UPLOAD_DIR.rglob("*")) == []
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []


def test_from_url_exit_zero_without_audio_is_no_audio(flask_client, monkeypatch):
    """A successful process that only wrote video is "no audio", and the video is removed.
    RU: Успешный процесс, который записал только видео, — «нет аудио», видео удаляется.
    """
    import app as app_module

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "silent.mp4").write_bytes(b"video")
        (Path(cwd) / "notes.txt").write_text("meta", encoding="utf-8")
        return _completed(cmd, code=0)

    _install_runner(monkeypatch, _runner)
    res = _post(flask_client)
    assert res.status_code == 400
    body = res.get_json()
    assert body["code"] == "no_audio"
    assert body["error"] == NO_AUDIO_ERROR_RU
    assert list(app_module.UPLOAD_DIR.rglob("*")) == []


def test_from_url_duration_filter_and_probe(flask_client, monkeypatch):
    """Known-too-long metadata and a too-long probe both refuse the track.
    RU: Слишком длинные метаданные и слишком длинный probe оба отклоняют трек.
    """
    import app as app_module

    audio = make_wav_bytes(seed="long")

    def _filtered(cmd, *, timeout, cwd):
        (Path(cwd) / "long.mp4").write_bytes(b"video")
        return _completed(
            cmd,
            code=1,
            stdout="long video does not pass filter (duration <=? 900), skipping ..",
        )

    _install_runner(monkeypatch, _filtered)
    res = _post(flask_client)
    assert res.status_code == 400
    body = res.get_json()
    assert body["code"] == "duration_exceeded"
    assert body["error"] == duration_error_message(DEFAULT_URL_MAX_DURATION_SECONDS)
    assert list(app_module.UPLOAD_DIR.rglob("*")) == []

    def _writes(cmd, *, timeout, cwd):
        (Path(cwd) / "long.mp3").write_bytes(audio)
        (Path(cwd) / "long.mp4").write_bytes(b"video")
        return _completed(cmd)

    _install_runner(monkeypatch, _writes, probed=10_000.0)
    res = _post(flask_client)
    assert res.status_code == 400
    assert res.get_json()["code"] == "duration_exceeded"
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []
    assert list(app_module.UPLOAD_DIR.rglob("*.mp4")) == []
    assert list(app_module.UPLOAD_DIR.rglob("*.mp3")) == []


def test_from_url_post_download_size_cap(flask_client, monkeypatch):
    """Audio larger than the URL byte cap is rejected and not registered.
    RU: Аудио больше потолка байтов ссылки отклоняется и не регистрируется.
    """
    import app as app_module

    monkeypatch.setenv("SOUNDDECK_URL_MAX_BYTES", "64")

    def _runner(cmd, *, timeout, cwd):
        assert cmd[cmd.index("--max-filesize") + 1] == "64"
        (Path(cwd) / "big.mp3").write_bytes(b"x" * 200)
        return _completed(cmd)

    _install_runner(monkeypatch, _runner)
    res = _post(flask_client)
    assert res.status_code == 400
    body = res.get_json()
    assert body["code"] == "download_too_large"
    assert body["error"] == size_error_message(64)
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []
    assert list(app_module.UPLOAD_DIR.rglob("*")) == []


def test_ingest_respects_smaller_upload_byte_cap(tmp_library, monkeypatch):
    """A positive SOUNDDECK upload cap shrinks the link download cap.
    RU: Положительный потолок загрузки уменьшает потолок скачивания по ссылке.
    """
    upload_dir, db_path, _backgrounds = tmp_library
    sounds = SoundManager(upload_dir=upload_dir, db_path=db_path, max_upload_bytes=80)
    seen = {}

    def _runner(cmd, *, timeout, cwd):
        seen["max"] = cmd[cmd.index("--max-filesize") + 1]
        (Path(cwd) / "big.mp3").write_bytes(b"y" * 120)
        return _completed(cmd)

    _install_runner(monkeypatch, _runner)
    with pytest.raises(SoundManagerError) as exc:
        ingest_url_as_track(sounds, _URL, nickname="Big")
    assert seen["max"] == "80"
    assert exc.value.code == "download_too_large"
    assert list(upload_dir.rglob("*")) == []


def test_index_exposes_url_field_and_keeps_file_upload(flask_client):
    """The library form has a link field and still uploads files via XHR.
    RU: Форма библиотеки имеет поле ссылки и по-прежнему грузит файлы через XHR.
    """
    html = flask_client.get("/").data.decode("utf-8")
    assert 'id="source-url"' in html
    assert 'id="upload-form"' in html
    assert 'id="file"' in html
    assert 'id="btn-upload"' in html
    assert "/api/tracks/from-url" in html
    assert 'phase: "download"' in html
    assert "Скачивание…" in html
    assert "Выберите файл или вставьте ссылку" in html
    assert "не оба сразу" in html
    assert "uploadTrackWithProgress(fd" in html
    assert 'xhr.open("POST", "/api/tracks")' in html
