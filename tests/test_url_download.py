"""Link → audio track (SOU-27). Hermetic: yt-dlp is mocked, no network.
RU: Ссылка → аудиотрек (SOU-27). Герметично: yt-dlp замокан, без сети.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import socket
import subprocess
from pathlib import Path
from unittest.mock import patch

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
    build_ffmpeg_audio_command,
    build_ytdlp_command,
    duration_error_message,
    effective_max_bytes,
    ingest_url_as_track,
    normalize_http_url,
    plan_audio_action,
    probe_audio_codec,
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


# Extension → codec for the hermetic probe. None means "no audio stream".
# RU: Расширение → кодек для герметичного зонда. None значит «нет аудиопотока».
_DEFAULT_CODECS = {
    ".opus": "opus",
    ".m4a": "aac",
    ".aac": "aac",
    ".mp3": "mp3",
    ".wav": "pcm_s16le",
    ".flac": "flac",
    ".ogg": "vorbis",
    ".webm": "opus",
    ".mp4": None,
    ".mkv": None,
}


def _install_runner(monkeypatch, runner, *, probed=None, codecs=None, transcode=None):
    """Replace yt-dlp, duration probe, and codec probe. No network, no FFmpeg.
    RU: Подменяет yt-dlp, probe длительности и кодека. Без сети и без FFmpeg.

    ``probed`` None skips the duration cap. ``codecs`` overrides the extension
    table (None value = no audio). ``transcode`` replaces the ffmpeg step;
    omitted, a real ffmpeg is not invoked unless the chosen file needs one.
    RU: ``probed`` None — без потолка по длительности. ``codecs`` перекрывает
    таблицу расширений (None = нет аудио). ``transcode`` подменяет шаг ffmpeg;
    без него реальный ffmpeg не вызывается, пока выбранный файл этого не требует.
    """
    monkeypatch.setattr("url_download.run_ytdlp", runner)
    monkeypatch.setattr(
        "url_download.probe_duration_seconds",
        lambda *_args, **_kwargs: probed,
    )
    table = dict(_DEFAULT_CODECS)
    if codecs:
        table.update(codecs)

    def _probe(path, *_args, **_kwargs):
        """Hermetic codec probe keyed by suffix.
        RU: Герметичный зонд кодека по суффиксу.
        """
        suffix = Path(path).suffix.lower()
        if suffix not in table:
            return (True, None)
        codec = table[suffix]
        if not codec:
            return (True, None)
        return (True, codec)

    monkeypatch.setattr("url_download.probe_audio_codec", _probe)
    if transcode is not None:
        monkeypatch.setattr("url_download.transcode_audio", transcode)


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


@pytest.mark.parametrize(
    ("returncode", "has_audio", "diagnostic", "reason"),
    [
        (0, True, "", None),
        (101, True, "", None),
        (1, False, "HTTP Error 403", "download_failed"),
        (0, True, "does not pass filter", "duration_exceeded"),
        (0, False, "", "no_audio"),
    ],
)
def test_ytdlp_result_log(
    sound_manager, monkeypatch, caplog, returncode, has_audio, diagnostic, reason
):
    """Log the usable result and process time, never the URL, title, argv or streams.
    RU: Логируем итог и время процесса, но не URL, название, команду или потоки вывода.
    """
    sound_manager.set_auto_loudness(False)
    monkeypatch.setenv("SOUNDDECK_URL_DOWNLOAD_TIMEOUT_SECONDS", "17")
    url = "https://user:secret-password@private.example/secret-path?token=secret-token"

    def _runner(cmd, *, timeout, cwd):
        if has_audio:
            (Path(cwd) / "private-title.opus").write_bytes(b"opus")
        return _completed(
            cmd, returncode, f"private-stdout {url}", f"{diagnostic}\nprivate-stderr {cwd}"
        )

    _install_runner(monkeypatch, _runner)
    with caplog.at_level(logging.INFO), patch("url_download.monotonic", side_effect=[1, 1.125]):
        if reason:
            with pytest.raises(SoundManagerError) as exc:
                ingest_url_as_track(sound_manager, url)
            assert exc.value.code == reason
        else:
            assert ingest_url_as_track(sound_manager, url)["originalName"] == "private-title.opus"

    events = [
        (r.levelno, r.message) for r in caplog.records
        if r.name == "sounddeck.url_download" and r.message.startswith("yt-dlp ")
    ]
    start, result = events
    assert start[0] == logging.INFO and "start timeout_s=17" in start[1]
    assert result[0] == (logging.WARNING if reason else logging.INFO)
    assert (f"failed reason={reason}" if reason else "succeeded") in result[1]
    assert f"returncode={returncode} elapsed_ms=125" in result[1]
    for marker in (
        "private-", "secret-", "private.example", "--ignore-config", ".ytdlp-",
        str(sound_manager.upload_dir), "HTTP Error", "does not pass filter",
    ):
        assert marker not in caplog.text


@pytest.mark.parametrize("reason", ["download_timeout", "downloader_unavailable", "process_error"])
def test_ytdlp_log_without_exit_code(sound_manager, monkeypatch, caplog, reason):
    """Exceptions can contain argv, output and paths; keep only the failure category.
    RU: Исключения могут содержать команду, вывод и пути; оставляем только категорию ошибки.
    """

    def _runner(cmd, *, timeout, cwd):
        if reason == "download_timeout":
            raise subprocess.TimeoutExpired(cmd, timeout, output=b"private-out", stderr=b"private-err")
        if reason == "downloader_unavailable":
            raise SoundManagerError("private-message", 503, code=reason)
        raise OSError(f"private-message {cwd}")

    _install_runner(monkeypatch, _runner)
    monkeypatch.setenv("SOUNDDECK_URL_DOWNLOAD_TIMEOUT_SECONDS", "17")
    error = OSError if reason == "process_error" else SoundManagerError
    with caplog.at_level(logging.INFO), pytest.raises(error):
        ingest_url_as_track(sound_manager, _URL)
    warnings = [r.message for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and f"yt-dlp failed reason={reason}" in warnings[0]
    assert "elapsed_ms=" in warnings[0] and "returncode=" not in warnings[0]
    if reason == "download_timeout":
        assert "timeout_s=17" in warnings[0]
    for marker in ("private-", "example.com", "--ignore-config", ".ytdlp-", "Traceback"):
        assert marker not in caplog.text


def test_ytdlp_media_failure_log(sound_manager, monkeypatch, caplog):
    """A failed remux must not expose the downloaded title or FFmpeg diagnostics.
    RU: Неудачный remux не должен раскрывать название скачанного файла и вывод FFmpeg.
    """

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "private-title.webm").write_bytes(b"opus")
        return _completed(cmd)

    _install_runner(monkeypatch, _runner)
    monkeypatch.setattr("url_download.shutil.which", lambda _: "ffmpeg")
    failed = _completed([], code=3, stderr="private-diagnostic")
    with caplog.at_level(logging.INFO), patch("url_download.subprocess.run", return_value=failed):
        with pytest.raises(SoundManagerError) as exc:
            ingest_url_as_track(sound_manager, _URL)
    assert exc.value.code == "extractor_unavailable"
    assert "ffmpeg remux failed returncode=3" in caplog.text
    assert "reason=extractor_unavailable returncode=0" in caplog.text
    assert "private-" not in caplog.text


def test_build_ytdlp_command_extracts_audio_without_keeping_video(tmp_path):
    """The argv downloads best audio and does not transcode to mp3.
    RU: Argv скачивает лучшее аудио и не перекодирует в mp3.
    """
    cmd = build_ytdlp_command(
        _URL,
        tmp_path,
        max_bytes=1024,
        max_duration_seconds=90,
        socket_timeout=20,
    )
    assert "-x" not in cmd
    assert "--audio-format" not in cmd
    assert "--audio-quality" not in cmd
    assert "mp3" not in cmd
    assert cmd[cmd.index("-f") + 1] == "bestaudio/best"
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
    assert DEFAULT_URL_MAX_BYTES == 1 * 1024 ** 3
    assert DEFAULT_URL_MAX_DURATION_SECONDS == 150 * 60
    assert DEFAULT_URL_TIMEOUT_SECONDS == 180
    assert MAX_URL_DURATION_SECONDS == DEFAULT_URL_MAX_DURATION_SECONDS
    assert resolve_url_max_bytes() == DEFAULT_URL_MAX_BYTES
    assert resolve_url_max_bytes("-1") == DEFAULT_URL_MAX_BYTES
    assert resolve_url_max_bytes("0") == DEFAULT_URL_MAX_BYTES
    assert resolve_url_max_bytes("nope") == DEFAULT_URL_MAX_BYTES
    assert resolve_url_max_bytes("4096") == 4096
    assert resolve_url_max_duration_seconds() == DEFAULT_URL_MAX_DURATION_SECONDS
    assert resolve_url_max_duration_seconds("45") == 45
    assert resolve_url_max_duration_seconds("9000") == 9000
    assert resolve_url_max_duration_seconds("999999") == MAX_URL_DURATION_SECONDS
    assert duration_error_message(DEFAULT_URL_MAX_DURATION_SECONDS).endswith("(максимум 150 мин)")
    assert resolve_url_timeout_seconds() == DEFAULT_URL_TIMEOUT_SECONDS
    assert resolve_url_timeout_seconds("30") == 30
    assert resolve_url_timeout_seconds("1") == 5
    assert resolve_url_timeout_seconds("180") == 180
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

    Final object is ``uploads/<uuid>.opus`` via ``add_track``: same track keys,
    SHA-256 ``contentHash``, tags, nickname, volume. Opus in an ``.opus`` file
    is kept (no ffmpeg). The ``.ytdlp-*`` directory and the ``.mp4`` are gone.
    Identical bytes uploaded as a file are a duplicate.
    RU: Итог — ``uploads/<uuid>.opus`` через ``add_track``: те же ключи трека,
    SHA-256 ``contentHash``, теги, никнейм, volume. Opus в файле ``.opus``
    остаётся (без ffmpeg). Каталог ``.ytdlp-*`` и ``.mp4`` удалены.
    Те же байты, загруженные файлом, — дубль.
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
        (root / "My Title.opus").write_bytes(audio)
        (root / "My Title.opus.part").write_bytes(b"partial")
        return _completed(cmd)

    def _no_transcode(*_args, **_kwargs):
        raise AssertionError("opus file must not be re-encoded")

    _install_runner(monkeypatch, _runner, transcode=_no_transcode)
    res = _post(flask_client, nickname="Clip", tags="meme, sfx")
    assert res.status_code == 201
    track = res.get_json()["track"]
    assert track["nickname"] == "Clip"
    assert track["tags"] == ["meme", "sfx"]
    assert track["originalName"] == "My Title.opus"
    assert track["contentHash"] == hashlib.sha256(audio).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{32}\.opus", track["filename"])
    stored = Path(track["path"])
    assert stored.parent == app_module.UPLOAD_DIR
    assert stored.name == track["filename"]
    assert stored.read_bytes() == audio
    assert b"this-is-video" not in stored.read_bytes()
    assert list(app_module.UPLOAD_DIR.glob(".ytdlp-*")) == []
    assert list(app_module.UPLOAD_DIR.rglob("*.mp4")) == []
    assert list(app_module.UPLOAD_DIR.rglob("*.part")) == []
    assert "-x" not in seen["cmd"]
    assert "--audio-format" not in seen["cmd"]
    assert "mp3" not in seen["cmd"]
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

    seen = {}

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "Hello Clip.m4a").write_bytes(b"aac-bytes")
        return _completed(cmd)

    def _transcode(source, dest, *, action, timeout):
        seen["action"] = action
        dest.write_bytes(audio)

    _install_runner(monkeypatch, _runner, transcode=_transcode)
    res = _post(flask_client, tags=["alpha", " beta "])
    assert res.status_code == 201
    track = res.get_json()["track"]
    assert seen["action"] == "encode"
    assert track["nickname"] == "Hello Clip"
    assert track["originalName"] == "Hello Clip.opus"
    assert track["filename"].endswith(".opus")
    assert track["tags"] == ["alpha", "beta"]


def test_from_url_uses_global_auto_loudness(flask_client, monkeypatch):
    """Registration goes through add_track, so global auto-loudness sets volume.
    RU: Регистрация идёт через add_track, поэтому глобальная автогромкость ставит volume.
    """
    audio = make_wav_bytes(seed="loud")

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "loud.opus").write_bytes(audio)
        return _completed(cmd)

    def _suggest(path, _target):
        import app as app_module

        assert Path(path).is_file()
        assert Path(path).suffix == ".opus"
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
            stdout=(
                "long video does not pass filter "
                f"(duration <=? {DEFAULT_URL_MAX_DURATION_SECONDS}), skipping .."
            ),
        )

    _install_runner(monkeypatch, _filtered)
    res = _post(flask_client)
    assert res.status_code == 400
    body = res.get_json()
    assert body["code"] == "duration_exceeded"
    assert body["error"] == duration_error_message(DEFAULT_URL_MAX_DURATION_SECONDS)
    assert list(app_module.UPLOAD_DIR.rglob("*")) == []

    def _writes(cmd, *, timeout, cwd):
        (Path(cwd) / "long.opus").write_bytes(audio)
        (Path(cwd) / "long.mp4").write_bytes(b"video")
        return _completed(cmd)

    _install_runner(monkeypatch, _writes, probed=10_000.0)
    res = _post(flask_client)
    assert res.status_code == 400
    assert res.get_json()["code"] == "duration_exceeded"
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []
    assert list(app_module.UPLOAD_DIR.rglob("*.mp4")) == []
    assert list(app_module.UPLOAD_DIR.rglob("*.opus")) == []


def test_from_url_post_download_size_cap(flask_client, monkeypatch):
    """Audio larger than the URL byte cap is rejected and not registered.
    RU: Аудио больше потолка байтов ссылки отклоняется и не регистрируется.
    """
    import app as app_module

    monkeypatch.setenv("SOUNDDECK_URL_MAX_BYTES", "64")

    def _runner(cmd, *, timeout, cwd):
        assert cmd[cmd.index("--max-filesize") + 1] == "64"
        (Path(cwd) / "big.opus").write_bytes(b"x" * 200)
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
        (Path(cwd) / "big.opus").write_bytes(b"y" * 120)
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
    assert ">Или ссылка (YouTube и другие сайты)</label>" in html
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


@pytest.mark.parametrize(
    ("codec", "suffix", "dest", "action"),
    [
        ("opus", ".opus", ".opus", "keep"),
        ("opus", ".webm", ".opus", "remux"),
        ("opus", ".ogg", ".opus", "remux"),
        ("OPUS", ".WEBM", ".opus", "remux"),
        ("aac", ".m4a", ".opus", "encode"),
        ("aac", ".mp4", ".opus", "encode"),
        ("aac", ".aac", ".opus", "encode"),
        ("m4a", ".mp4", ".opus", "encode"),
        ("mp4a.40.2", ".mp4", ".opus", "encode"),
        ("mp3", ".mp3", ".opus", "encode"),
        ("vorbis", ".ogg", ".opus", "encode"),
        ("flac", ".flac", ".opus", "encode"),
        ("pcm_s16le", ".wav", ".opus", "encode"),
        ("alac", ".m4a", ".opus", "encode"),
        (None, ".opus", ".opus", "keep"),
        (None, ".m4a", ".opus", "encode"),
        (None, ".webm", ".opus", "encode"),
    ],
)
def test_plan_audio_action_stores_opus_only(codec, suffix, dest, action):
    """Opus is copied; AAC and every other codec are encoded to Opus.
    RU: Opus копируется; AAC и любой другой кодек кодируются в Opus.
    """
    assert plan_audio_action(codec, suffix) == (dest, action)


def test_ffmpeg_audio_command_copies_or_encodes_without_video():
    """Remux argv is stream copy; encode argv is libopus; both drop video.
    RU: Argv remux — copy потока; argv encode — libopus; оба убирают видео.
    """
    remux = build_ffmpeg_audio_command(
        Path("Song.webm"),
        Path("Song.opus"),
        action="remux",
        ffmpeg_bin="ffmpeg",
    )
    assert remux[remux.index("-c:a") + 1] == "copy"
    assert "libopus" not in remux
    assert "-vn" in remux
    assert "0:a:0" in remux
    assert remux[-1].endswith("Song.opus")

    encoded = build_ffmpeg_audio_command(
        Path("Song.mp3"),
        Path("Song.opus"),
        action="encode",
        ffmpeg_bin="ffmpeg",
    )
    assert encoded[encoded.index("-c:a") + 1] == "libopus"
    assert "copy" not in encoded
    assert "-vn" in encoded
    assert encoded[-1].endswith("Song.opus")


def test_probe_audio_codec_prefers_ffprobe_and_normalizes(tmp_path):
    """ffprobe codec_name is the audio codec; mp4a.* counts as AAC.
    RU: codec_name ffprobe — кодек аудио; mp4a.* считается AAC.
    """
    audio = tmp_path / "a.webm"
    audio.write_bytes(b"fake")

    class _Result:
        """ffprobe csv codec line.
        RU: Строка кодека ffprobe в csv.
        """

        returncode = 0
        stdout = "mp4a.40.2\n"
        stderr = ""

    with patch("url_download.shutil.which", side_effect=lambda name: "ffprobe" if name == "ffprobe" else None):
        with patch("url_download.subprocess.run", return_value=_Result()) as run:
            assert probe_audio_codec(audio) == (True, "aac")
    argv = run.call_args.args[0]
    assert argv[0] == "ffprobe"
    assert "a:0" in argv


def test_probe_audio_codec_falls_back_to_ffmpeg_banner(tmp_path):
    """When ffprobe is missing, the Audio: line from ffmpeg -i is enough.
    RU: Если ffprobe нет, хватает строки Audio: из ffmpeg -i.
    """
    audio = tmp_path / "a.mp4"
    audio.write_bytes(b"fake")

    class _Result:
        """ffmpeg -i banner with an AAC audio stream.
        RU: Баннер ffmpeg -i с аудиопотоком AAC.
        """

        returncode = 1
        stdout = ""
        stderr = "Stream #0:1(und): Audio: aac (LC), 44100 Hz, stereo\n"

    def _which(name):
        """Only ffmpeg is installed.
        RU: Установлен только ffmpeg.
        """
        return "ffmpeg" if name == "ffmpeg" else None

    with patch("url_download.shutil.which", side_effect=_which):
        with patch("url_download.subprocess.run", return_value=_Result()) as run:
            assert probe_audio_codec(audio) == (True, "aac")
    assert run.call_args.args[0][0] == "ffmpeg"


def test_probe_audio_codec_reports_missing_binaries(tmp_path):
    """No ffprobe and no ffmpeg is not the same as a file without audio.
    RU: Нет ffprobe и ffmpeg — это не то же самое, что файл без аудио.
    """
    audio = tmp_path / "a.webm"
    audio.write_bytes(b"x")
    with patch("url_download.shutil.which", return_value=None):
        with patch("url_download.subprocess.run") as run:
            assert probe_audio_codec(audio) == (False, None)
    run.assert_not_called()


def test_from_url_remuxes_opus_webm_without_reencode(flask_client, monkeypatch):
    """WebM Opus is remuxed to .opus with stream copy; the video file is dropped.
    RU: WebM Opus remux-ится в .opus с copy потока; видеофайл убирается.
    """
    import app as app_module

    stored = make_wav_bytes(seed="opus-remux")
    seen = {}

    def _runner(cmd, *, timeout, cwd):
        root = Path(cwd)
        (root / "Song Title.webm").write_bytes(b"container-with-video")
        (root / "extra.mp4").write_bytes(b"video-bytes")
        return _completed(cmd)

    def _transcode(source, dest, *, action, timeout):
        seen["action"] = action
        seen["source"] = Path(source).name
        seen["cmd"] = build_ffmpeg_audio_command(source, dest, action=action, ffmpeg_bin="ffmpeg")
        dest.write_bytes(stored)

    _install_runner(monkeypatch, _runner, transcode=_transcode)
    res = _post(flask_client, nickname="Nick", tags="live")
    assert res.status_code == 201
    track = res.get_json()["track"]
    assert seen["action"] == "remux"
    assert seen["source"] == "Song Title.webm"
    assert seen["cmd"][seen["cmd"].index("-c:a") + 1] == "copy"
    assert "libopus" not in seen["cmd"]
    assert "-vn" in seen["cmd"]
    assert track["originalName"] == "Song Title.opus"
    assert track["nickname"] == "Nick"
    assert track["tags"] == ["live"]
    assert track["filename"].endswith(".opus")
    assert track["contentHash"] == hashlib.sha256(stored).hexdigest()
    assert Path(track["path"]).read_bytes() == stored
    assert list(app_module.UPLOAD_DIR.rglob("*.webm")) == []
    assert list(app_module.UPLOAD_DIR.rglob("*.mp4")) == []
    assert list(app_module.UPLOAD_DIR.glob(".ytdlp-*")) == []


def test_from_url_encodes_aac_to_opus(flask_client, monkeypatch):
    """AAC is encoded to .opus. It is not kept as .m4a.
    RU: AAC кодируется в .opus. Как .m4a он не остаётся.
    """
    stored = make_wav_bytes(seed="aac-encode")
    seen = {}

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "Clip.mp4").write_bytes(b"mp4-bytes")
        return _completed(cmd)

    def _transcode(source, dest, *, action, timeout):
        seen["action"] = action
        seen["cmd"] = build_ffmpeg_audio_command(source, dest, action=action, ffmpeg_bin="ffmpeg")
        dest.write_bytes(stored)

    _install_runner(monkeypatch, _runner, codecs={".mp4": "aac"}, transcode=_transcode)
    res = _post(flask_client)
    assert res.status_code == 201
    track = res.get_json()["track"]
    assert seen["action"] == "encode"
    assert seen["cmd"][seen["cmd"].index("-c:a") + 1] == "libopus"
    assert "copy" not in seen["cmd"]
    assert "-vn" in seen["cmd"]
    assert track["originalName"] == "Clip.opus"
    assert track["nickname"] == "Clip"
    assert track["filename"].endswith(".opus")
    assert not track["filename"].endswith(".m4a")
    assert track["contentHash"] == hashlib.sha256(stored).hexdigest()


def test_from_url_encodes_other_codecs_to_opus(flask_client, monkeypatch):
    """A non-Opus source is encoded to Opus once.
    RU: Источник не-Opus один раз кодируется в Opus.
    """
    stored = make_wav_bytes(seed="encode-opus")
    seen = {}

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "Other.mp3").write_bytes(b"mp3-bytes")
        return _completed(cmd)

    def _transcode(source, dest, *, action, timeout):
        seen["action"] = action
        seen["cmd"] = build_ffmpeg_audio_command(source, dest, action=action, ffmpeg_bin="ffmpeg")
        dest.write_bytes(stored)

    _install_runner(monkeypatch, _runner, transcode=_transcode)
    res = _post(flask_client, tags=["sfx"])
    assert res.status_code == 201
    track = res.get_json()["track"]
    assert seen["action"] == "encode"
    assert seen["cmd"][seen["cmd"].index("-c:a") + 1] == "libopus"
    assert "copy" not in seen["cmd"]
    assert "-vn" in seen["cmd"]
    assert track["originalName"] == "Other.opus"
    assert track["nickname"] == "Other"
    assert track["tags"] == ["sfx"]
    assert track["filename"].endswith(".opus")
    assert track["contentHash"] == hashlib.sha256(stored).hexdigest()


def test_from_url_remux_without_ffmpeg_is_unavailable(flask_client, monkeypatch):
    """A container that still needs ffmpeg returns the existing FFmpeg toast.
    RU: Контейнер, которому всё ещё нужен ffmpeg, возвращает прежний тост FFmpeg.
    """
    import app as app_module

    def _runner(cmd, *, timeout, cwd):
        (Path(cwd) / "Need.webm").write_bytes(b"webm")
        (Path(cwd) / "clip.mp4").write_bytes(b"video")
        return _completed(cmd)

    _install_runner(monkeypatch, _runner)
    monkeypatch.setattr("url_download.shutil.which", lambda _name: None)
    res = _post(flask_client)
    assert res.status_code == 503
    body = res.get_json()
    assert body["code"] == "extractor_unavailable"
    assert body["error"] == FFMPEG_ERROR_RU
    assert list(app_module.UPLOAD_DIR.rglob("*")) == []
    assert flask_client.get("/api/tracks").get_json()["tracks"] == []
