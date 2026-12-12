"""Unit tests for ffprobe/ffmpeg duration probing.
RU: Юнит-тесты зондирования длительности через ffprobe/ffmpeg.
"""

from __future__ import annotations

from unittest.mock import patch

from media_duration import probe_duration_seconds


def test_probe_prefers_ffprobe(tmp_path):
    """ffprobe format=duration wins when it returns a positive float.
    RU: ffprobe format=duration побеждает, если вернул положительный float.
    """
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"fake")

    class _Result:
        """Minimal subprocess.run result stand-in.
        RU: Минимальная подмена результата subprocess.run.
        """

        returncode = 0
        stdout = "12.5\n"
        stderr = ""

    with patch("media_duration.shutil.which", side_effect=lambda name: name):
        with patch("media_duration.subprocess.run", return_value=_Result()) as run:
            got = probe_duration_seconds(audio)
    assert got == 12.5
    assert run.call_args.args[0][0] == "ffprobe"
    assert "format=duration" in run.call_args.args[0]


def test_probe_falls_back_to_ffmpeg_stderr(tmp_path):
    """When ffprobe is missing, parse Duration from ffmpeg -i stderr.
    RU: Если ffprobe нет, парсим Duration из stderr ffmpeg -i.
    """
    audio = tmp_path / "b.wav"
    audio.write_bytes(b"fake")

    class _Result:
        """ffmpeg -i style stderr with a Duration line.
        RU: stderr в стиле ffmpeg -i со строкой Duration.
        """

        returncode = 1
        stdout = ""
        stderr = "Input #0\n  Duration: 00:01:30.25, start: 0.000000\n"

    def _which(name: str):
        """Only expose ffmpeg on PATH.
        RU: Отдаёт в PATH только ffmpeg.
        """
        return "ffmpeg" if name == "ffmpeg" else None

    with patch("media_duration.shutil.which", side_effect=_which):
        with patch("media_duration.subprocess.run", return_value=_Result()) as run:
            got = probe_duration_seconds(audio)
    assert got == 90.25
    assert run.call_args.args[0][0] == "ffmpeg"


def test_probe_returns_none_for_missing_file(tmp_path):
    """Missing path → None without spawning a process.
    RU: Нет файла → None без запуска процесса.
    """
    with patch("media_duration.subprocess.run") as run:
        assert probe_duration_seconds(tmp_path / "nope.mp3") is None
    run.assert_not_called()


def test_probe_rejects_non_positive_ffprobe(tmp_path):
    """Zero / N/A / negative ffprobe output must not become a duration.
    RU: Ноль / N/A / отрицательный вывод ffprobe не должен стать duration.
    """
    audio = tmp_path / "c.ogg"
    audio.write_bytes(b"x")

    class _Result:
        returncode = 0
        stdout = "N/A\n"
        stderr = ""

    with patch("media_duration.shutil.which", return_value="ffprobe"):
        with patch("media_duration.subprocess.run", return_value=_Result()):
            assert probe_duration_seconds(audio) is None
