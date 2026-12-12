"""Loudness measure helpers and upload auto-adjust tests.
RU: Тесты измерения громкости и авторегулировки при загрузке.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from loudness import (
    DEFAULT_TARGET_LUFS,
    clamp_target_lufs,
    measure_integrated_lufs,
    suggest_volume_for_file,
    volume_for_lufs,
)
from sound_manager import SoundManagerError


def test_volume_for_lufs_math():
    """Quieter clips get gain > 1; louder clips get gain < 1 (clamped).
    RU: Тихие клипы → gain > 1; громкие → gain < 1 (с clamp).
    """
    assert volume_for_lufs(-16.0, -16.0) == pytest.approx(1.0)
    # ~6 dB quieter than target → ~2.0 linear (near max clamp).
    # RU: ~на 6 дБ тише цели → ~2.0 линейно (около max clamp).
    assert volume_for_lufs(-22.0, -16.0) == pytest.approx(1.995, abs=0.01)
    assert volume_for_lufs(-40.0, -16.0) == 2.0  # hard clamp
    # 6 dB louder → ~0.5.
    # RU: на 6 дБ громче → ~0.5.
    assert volume_for_lufs(-10.0, -16.0) == pytest.approx(0.5, abs=0.01)


def test_clamp_target_lufs():
    """Global target LUFS is clamped into the supported range.
    RU: Глобальная цель LUFS ограничивается поддерживаемым диапазоном.
    """
    assert clamp_target_lufs(-16) == -16.0
    assert clamp_target_lufs(-100) == -50.0
    assert clamp_target_lufs(5) == 0.0
    assert clamp_target_lufs(0) == 0.0
    with pytest.raises(ValueError):
        clamp_target_lufs("nope")


def test_measure_parses_loudnorm_stderr(tmp_path):
    """measure_integrated_lufs extracts input_i from mocked FFmpeg stderr.
    RU: measure_integrated_lufs достаёт input_i из замоканного stderr FFmpeg.
    """
    audio = tmp_path / "clip.wav"
    audio.write_bytes(b"RIFF")
    fake_stderr = """
[Parsed_loudnorm_0 @ 0x1]
{
	"input_i" : "-22.00",
	"input_tp" : "-3.00",
	"input_lra" : "1.00",
	"input_thresh" : "-32.00",
	"output_i" : "-16.00",
	"output_tp" : "-1.50",
	"output_lra" : "1.00",
	"output_thresh" : "-26.00",
	"normalization_type" : "linear",
	"target_offset" : "0.00"
}
"""

    class _Result:
        returncode = 0
        stderr = fake_stderr
        stdout = ""

    with patch("loudness.shutil.which", return_value="ffmpeg"):
        with patch("loudness.subprocess.run", return_value=_Result()) as run:
            measured = measure_integrated_lufs(audio)
    assert measured == pytest.approx(-22.0)
    assert run.call_args.args[0][0] == "ffmpeg"
    assert "loudnorm=" in " ".join(run.call_args.args[0])


def test_suggest_volume_for_file(tmp_path):
    """suggest_volume_for_file maps measured LUFS to clamped track volume.
    RU: suggest_volume_for_file переводит измеренный LUFS в clamped volume трека.
    """
    audio = tmp_path / "clip.wav"
    audio.write_bytes(b"RIFF")
    with patch("loudness.measure_integrated_lufs", return_value=-22.0):
        vol = suggest_volume_for_file(audio, target_lufs=-16.0)
    assert vol == pytest.approx(1.995, abs=0.01)


def test_settings_target_lufs_persists(sound_manager):
    """target LUFS is stored in SQLite settings and returned by get_settings.
    RU: Цель LUFS хранится в SQLite settings и отдаётся через get_settings.
    """
    assert sound_manager.get_target_lufs() == DEFAULT_TARGET_LUFS
    assert sound_manager.set_target_lufs(-14.5) == pytest.approx(-14.5)
    assert sound_manager.get_target_lufs() == pytest.approx(-14.5)
    snap = sound_manager.get_settings()
    assert snap["targetLufs"] == pytest.approx(-14.5)
    # Global autoLoudness defaults ON (SOU-55).
    # RU: Глобальный autoLoudness по умолчанию ВКЛ (SOU-55).
    assert snap["autoLoudness"] is True
    assert snap["defaults"]["autoLoudness"] is True


def test_set_target_lufs_rejects_bad(sound_manager):
    """Invalid target LUFS raises SoundManagerError 400.
    RU: Некорректная цель LUFS даёт SoundManagerError 400.
    """
    with pytest.raises(SoundManagerError) as exc:
        sound_manager.set_target_lufs("loud")
    assert exc.value.status_code == 400


def test_settings_auto_loudness_persists(sound_manager):
    """autoLoudness persists in SQLite settings (global, not per-track).
    RU: autoLoudness сохраняется в SQLite settings (глобально, не per-track).
    """
    from sound_manager import SoundManager

    assert sound_manager.get_auto_loudness() is True
    assert sound_manager.set_auto_loudness(False) is False
    assert sound_manager.get_auto_loudness() is False
    again = SoundManager(
        upload_dir=sound_manager.upload_dir,
        db_path=sound_manager.db_path,
    )
    assert again.get_auto_loudness() is False
    assert again.set_auto_loudness(True) is True
    assert again.get_settings()["autoLoudness"] is True


def test_set_auto_loudness_rejects_bad(sound_manager):
    """Invalid autoLoudness raises SoundManagerError 400.
    RU: Некорректный autoLoudness даёт SoundManagerError 400.
    """
    with pytest.raises(SoundManagerError) as exc:
        sound_manager.set_auto_loudness("maybe")
    assert exc.value.status_code == 400


def test_add_track_auto_loudness_sets_volume(sound_manager, wav_file_storage):
    """Global autoLoudness ON writes suggested volume without touching file bytes.
    RU: Глобальный autoLoudness ВКЛ пишет suggested volume, не трогая байты файла.
    """
    sound_manager.set_target_lufs(-16.0)
    sound_manager.set_auto_loudness(True)
    with patch("loudness.suggest_volume_for_file", return_value=1.25) as suggest:
        track = sound_manager.add_track(
            wav_file_storage("auto.wav"),
            nickname="Auto",
        )
    suggest.assert_called_once()
    assert track["volume"] == pytest.approx(1.25)
    assert Path(track["path"]).exists()
    # File is still the original WAV payload (no re-encode).
    # RU: Файл — исходный WAV (без перекодирования).
    assert Path(track["path"]).stat().st_size > 0


def test_add_track_without_auto_keeps_default_volume(sound_manager, wav_file_storage):
    """With global autoLoudness OFF, volume stays at the default 1.0.
    RU: При глобальном autoLoudness ВЫКЛ volume остаётся 1.0 по умолчанию.
    """
    sound_manager.set_auto_loudness(False)
    with patch("loudness.suggest_volume_for_file") as suggest:
        track = sound_manager.add_track(
            wav_file_storage("plain.wav"),
            nickname="Plain",
        )
    suggest.assert_not_called()
    assert track["volume"] == 1.0


def test_add_track_auto_loudness_failure_keeps_default(sound_manager, wav_file_storage):
    """If measurement fails, upload still succeeds with volume=1.0.
    RU: Если измерение падает, загрузка всё равно успешна с volume=1.0.
    """
    sound_manager.set_auto_loudness(True)
    with patch("loudness.suggest_volume_for_file", return_value=None):
        track = sound_manager.add_track(
            wav_file_storage("fail.wav"),
            nickname="Fail",
        )
    assert track["volume"] == 1.0


def test_api_settings_and_auto_loudness_upload(flask_client):
    """API: GET/PATCH global autoLoudness; uploads follow the setting (SOU-55).
    RU: API: GET/PATCH глобального autoLoudness; загрузки следуют настройке (SOU-55).
    """
    import io

    from tests.helpers import make_wav_bytes

    got = flask_client.get("/api/settings")
    assert got.status_code == 200
    body = got.get_json()
    assert body["ok"] is True
    assert body["settings"]["targetLufs"] == DEFAULT_TARGET_LUFS
    assert body["settings"]["autoLoudness"] is True
    assert body["settings"]["defaults"]["autoLoudness"] is True
    # Rotate interval ships in the same settings snapshot (default 45s).
    # RU: Интервал ротации в том же снимке settings (по умолчанию 45 с).
    assert body["settings"]["backgroundRotateSeconds"] == 45

    patched = flask_client.patch("/api/settings", json={"targetLufs": -18})
    assert patched.status_code == 200
    assert patched.get_json()["settings"]["targetLufs"] == pytest.approx(-18.0)

    missing = flask_client.patch("/api/settings", json={})
    assert missing.status_code == 400

    # Default ON: upload measures loudness from the global setting (ignore form field).
    # RU: По умолчанию ВКЛ: загрузка меряет громкость из глобальной настройки (form игнор).
    with patch("loudness.suggest_volume_for_file", return_value=0.75):
        created = flask_client.post(
            "/api/tracks",
            data={
                "file": (io.BytesIO(make_wav_bytes(seed="norm.wav")), "norm.wav"),
                "nickname": "Norm",
                # Stale per-upload field must not override the global setting.
                # RU: Устаревшее per-upload поле не должно перекрывать глобальную настройку.
                "autoLoudness": "0",
            },
            content_type="multipart/form-data",
        )
    assert created.status_code == 201
    assert created.get_json()["track"]["volume"] == pytest.approx(0.75)

    # Turn OFF globally — next upload keeps volume 1.0 even if form says 1.
    # RU: Глобально ВЫКЛ — следующая загрузка оставляет volume 1.0, даже если form=1.
    off = flask_client.patch("/api/settings", json={"autoLoudness": False})
    assert off.status_code == 200
    assert off.get_json()["settings"]["autoLoudness"] is False
    assert off.get_json()["autoLoudness"] is False

    with patch("loudness.suggest_volume_for_file") as suggest:
        plain = flask_client.post(
            "/api/tracks",
            data={
                "file": (io.BytesIO(make_wav_bytes(seed="plain.wav")), "plain.wav"),
                "nickname": "Plain",
                "autoLoudness": "1",
            },
            content_type="multipart/form-data",
        )
    suggest.assert_not_called()
    assert plain.status_code == 201
    assert plain.get_json()["track"]["volume"] == 1.0

    # Snake_case alias works for PATCH.
    # RU: Snake_case алиас работает для PATCH.
    snake = flask_client.patch("/api/settings", json={"auto_loudness": True})
    assert snake.status_code == 200
    assert snake.get_json()["settings"]["autoLoudness"] is True


def test_recompute_all_volumes(sound_manager, wav_file_storage):
    """recompute_all_volumes rewrites track volumes toward the current target.
    RU: recompute_all_volumes переписывает volume треков под текущую цель.
    """
    # Disable auto-loudness so insert volume stays 1.0 without mocking measure.
    # RU: Выключаем авторегулировку, чтобы volume при insert остался 1.0 без мока.
    sound_manager.set_auto_loudness(False)
    a = sound_manager.add_track(wav_file_storage("a.wav"), nickname="A")
    b = sound_manager.add_track(wav_file_storage("b.wav"), nickname="B")
    sound_manager.update_volume(a["id"], 1.0)
    sound_manager.update_volume(b["id"], 1.0)
    sound_manager.set_target_lufs(-16.0)

    def _suggest(path, target_lufs=-16.0, **_kwargs):
        """Return different gains per filename for the batch recompute test.
        RU: Разные gain по имени файла для теста пакетного пересчёта.
        """
        name = Path(path).name
        if a["filename"] in name:
            return 1.5
        if b["filename"] in name:
            return None  # simulate measure failure
        return 1.0

    with patch("loudness.suggest_volume_for_file", side_effect=_suggest):
        result = sound_manager.recompute_all_volumes()

    assert result["targetLufs"] == pytest.approx(-16.0)
    assert len(result["updated"]) == 1
    assert result["updated"][0]["id"] == a["id"]
    assert result["updated"][0]["volume"] == pytest.approx(1.5)
    assert len(result["failed"]) == 1
    assert result["failed"][0]["id"] == b["id"]
    assert sound_manager.get_track(a["id"])["volume"] == pytest.approx(1.5)
    assert sound_manager.get_track(b["id"])["volume"] == 1.0


def test_api_recompute_volumes_updates_queue(flask_client):
    """POST recompute-volumes updates library + queued volume snapshots.
    RU: POST recompute-volumes обновляет library и снимки volume в очереди.
    """
    import io

    from tests.helpers import make_wav_bytes

    # Off during create so upload does not call measure before recompute.
    # RU: Выкл при create, чтобы upload не вызывал measure до recompute.
    flask_client.patch("/api/settings", json={"autoLoudness": False})
    created = flask_client.post(
        "/api/tracks",
        data={
            "file": (io.BytesIO(make_wav_bytes(seed="batch.wav")), "batch.wav"),
            "nickname": "Batch",
        },
        content_type="multipart/form-data",
    )
    track = created.get_json()["track"]
    flask_client.post("/api/queue", json={"trackId": track["id"]})

    with patch("loudness.suggest_volume_for_file", return_value=1.8):
        res = flask_client.post("/api/settings/recompute-volumes")
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    assert len(body["updated"]) == 1
    assert body["updated"][0]["volume"] == pytest.approx(1.8)
    listed = flask_client.get("/api/tracks").get_json()["tracks"]
    assert listed[0]["volume"] == pytest.approx(1.8)
    snap = flask_client.get("/api/queue").get_json()
    assert snap["queue"][0]["volume"] == pytest.approx(1.8)


def test_ui_exposes_auto_loudness_and_target_controls(flask_client):
    """Index HTML exposes global auto-loudness in settings (not upload form).
    RU: HTML: глобальная авторегулировка в settings (не в форме загрузки).
    """
    html = flask_client.get("/").data.decode("utf-8")
    assert 'id="auto-loudness"' in html
    assert "Авторегулировка громкости при загрузке" in html
    assert 'id="target-lufs"' in html
    assert 'min="-50"' in html
    assert 'max="0"' in html
    assert 'id="btn-save-target-lufs"' in html
    assert 'id="btn-recompute-volumes"' in html
    assert "/api/settings/recompute-volumes" in html
    # Upload form no longer sends per-track autoLoudness (SOU-55).
    # RU: Форма загрузки больше не шлёт per-track autoLoudness (SOU-55).
    assert 'fd.set("autoLoudness"' not in html
    assert 'name="autoLoudness"' not in html
    assert "autoLoudness: enabled" in html or 'JSON.stringify({ autoLoudness:' in html
    assert "/api/settings" in html
