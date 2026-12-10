"""Discord bot helpers — offline unit tests with mocks (no live Discord).
RU: Хелперы Discord-бота — офлайн юнит-тесты с моками (без живого Discord).
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot import DiscordBotService, _optional_int
from queue_service import QueueService
from sound_manager import SoundManager


@pytest.fixture
def bot_pair(tmp_library, monkeypatch):
    """Build a disabled DiscordBotService with temp library + queue.
    RU: Собирает выключенный DiscordBotService с временной библиотекой + очередью.
    """
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    upload_dir, db_path = tmp_library
    sounds = SoundManager(upload_dir=upload_dir, db_path=db_path)
    queue = QueueService()
    bot = DiscordBotService(queue=queue, sounds=sounds)
    return bot, queue, sounds


def test_optional_int():
    """_optional_int parses ints and treats blanks as None.
    RU: _optional_int парсит int и трактует пустые значения как None.
    """
    assert _optional_int(None) is None
    assert _optional_int("") is None
    assert _optional_int("  ") is None
    assert _optional_int("42") == 42


def test_disabled_without_token(bot_pair):
    """Without a token the bot stays disabled and not connected.
    RU: Без токена бот остаётся disabled и не подключён.
    """
    bot, _, _ = bot_pair
    assert bot.enabled is False
    assert bot.client is None
    status = bot.status()
    assert status["enabled"] is False
    assert status["connected"] is False
    assert status["ready"] is False


def test_start_noop_without_token(bot_pair):
    """start() is a no-op when DISCORD_TOKEN is missing.
    RU: start() ничего не делает, если нет DISCORD_TOKEN.
    """
    bot, _, _ = bot_pair
    bot.start()
    assert bot._thread is None
    assert bot._loop is None
    assert bot.client is None


def test_join_raises_without_token(bot_pair):
    """join() raises when the bot is disabled.
    RU: join() бросает исключение, когда бот выключен.
    """
    bot, _, _ = bot_pair
    with pytest.raises(RuntimeError, match="DISCORD_TOKEN"):
        bot.join(1, 2)


def test_skip_raises_without_token(bot_pair):
    """skip() raises when the bot is disabled.
    RU: skip() бросает исключение, когда бот выключен.
    """
    bot, _, _ = bot_pair
    with pytest.raises(RuntimeError, match="DISCORD_TOKEN"):
        bot.skip()


def test_leave_without_loop_returns_status(bot_pair):
    """leave() returns status without error when no loop is running.
    RU: leave() возвращает status без ошибки, если loop не запущен.
    """
    bot, _, _ = bot_pair
    status = bot.leave()
    assert status["enabled"] is False


def test_defaults_from_env(tmp_library, monkeypatch):
    """Guild/channel defaults and enabled flag come from env vars.
    RU: Значения guild/channel по умолчанию и флаг enabled берутся из env.
    """
    monkeypatch.setenv("DISCORD_TOKEN", "unit-test-placeholder")
    monkeypatch.setenv("DISCORD_GUILD_ID", "111")
    monkeypatch.setenv("DISCORD_VOICE_CHANNEL_ID", "222")
    upload_dir, db_path = tmp_library
    bot = DiscordBotService(
        queue=QueueService(),
        sounds=SoundManager(upload_dir=upload_dir, db_path=db_path),
    )
    assert bot.enabled is True
    assert bot.client is None  # still lazy until start()
    assert bot.default_guild_id == 111
    assert bot.default_channel_id == 222
    assert bot.status()["defaults"] == {"guildId": "111", "channelId": "222"}


def test_pump_queue_plays_with_mocked_voice(bot_pair, tmp_path):
    """_pump_queue plays the next queued file through FFmpegPCMAudio.
    RU: _pump_queue играет следующий файл очереди через FFmpegPCMAudio.
    """
    bot, queue, _ = bot_pair
    audio = tmp_path / "x.wav"
    audio.write_bytes(b"RIFF....WAVE")
    queue.enqueue(
        {
            "id": "t1",
            "nickname": "X",
            "filename": "x.wav",
            "path": str(audio),
            "url": "/media/x.wav",
        }
    )

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    bot._voice = voice
    bot._stop_requested = False

    async def _run():
        """Drive _pump_queue on a temporary event loop.
        RU: Запускает _pump_queue на временном event loop.
        """
        bot._loop = asyncio.get_running_loop()
        fake_source = object()
        with patch("bot.discord.FFmpegPCMAudio", return_value=fake_source) as ffmpeg:
            await bot._pump_queue()
        return ffmpeg, fake_source

    ffmpeg, fake_source = asyncio.run(_run())
    ffmpeg.assert_called_once_with(str(audio))
    voice.play.assert_called_once()
    assert voice.play.call_args.args[0] is fake_source
    assert queue.snapshot()["nowPlaying"]["trackId"] == "t1"
    assert queue.snapshot()["queue"] == []


def test_pump_skips_missing_file(bot_pair):
    """Missing audio files are skipped without calling voice.play.
    RU: Отсутствующие аудиофайлы пропускаются без вызова voice.play.
    """
    bot, queue, _ = bot_pair
    queue.enqueue(
        {
            "id": "missing",
            "nickname": "Gone",
            "filename": "gone.wav",
            "path": "/nonexistent/gone.wav",
            "url": "/media/gone.wav",
        }
    )
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    bot._voice = voice

    async def _run():
        """Pump once and flush the follow-up empty-queue task.
        RU: Один pump и сброс follow-up задачи для пустой очереди.
        """
        bot._loop = asyncio.get_running_loop()
        await bot._pump_queue()
        # Let the follow-up task for empty queue finish.
        # RU: Даём завершиться follow-up задаче для пустой очереди.
        await asyncio.sleep(0)

    asyncio.run(_run())
    voice.play.assert_not_called()
    assert queue.snapshot()["nowPlaying"] is None
    assert queue.snapshot()["queue"] == []


def test_stop_clears_queue_and_stops_voice(bot_pair):
    """_stop clears queue/nowPlaying and stops active voice playback.
    RU: _stop очищает очередь/nowPlaying и останавливает активное воспроизведение.
    """
    bot, queue, _ = bot_pair
    queue.enqueue(
        {
            "id": "t1",
            "nickname": "X",
            "filename": "x.wav",
            "path": "/tmp/x.wav",
            "url": "/media/x.wav",
        }
    )
    queue.pop_next()

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = True
    voice.is_paused.return_value = False
    bot._voice = voice

    status = asyncio.run(bot._stop())
    voice.stop.assert_called_once()
    snap = queue.snapshot()
    assert snap["queue"] == []
    assert snap["nowPlaying"] is None
    assert status["connected"] is True


def test_skip_stops_current_track(bot_pair):
    """_skip flags skip and stops the current voice track.
    RU: _skip ставит флаг skip и останавливает текущий voice-трек.
    """
    bot, _, _ = bot_pair
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = True
    voice.is_paused.return_value = False
    bot._voice = voice

    asyncio.run(bot._skip())
    assert bot._skip_requested is True
    voice.stop.assert_called_once()


def test_leave_disconnects_and_clears(bot_pair):
    """_leave disconnects voice and clears queue membership.
    RU: _leave отключает voice и очищает очередь.
    """
    bot, queue, _ = bot_pair
    queue.enqueue(
        {
            "id": "t1",
            "nickname": "X",
            "filename": "x.wav",
            "path": "/tmp/x.wav",
            "url": "/media/x.wav",
        }
    )
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    voice.disconnect = AsyncMock()
    bot._voice = voice
    bot._guild_id = 1
    bot._channel_id = 2

    status = asyncio.run(bot._leave())
    voice.disconnect.assert_awaited_once()
    assert bot._voice is None
    assert bot._guild_id is None
    assert queue.snapshot()["queue"] == []
    assert status["connected"] is False


def test_after_track_advances_queue(bot_pair, tmp_path):
    """_after_track advances to the next queued item after playback ends.
    RU: _after_track переходит к следующему элементу очереди после конца трека.
    """
    bot, queue, _ = bot_pair
    audio = tmp_path / "y.wav"
    audio.write_bytes(b"RIFF")
    queue.enqueue(
        {
            "id": "t2",
            "nickname": "Y",
            "filename": "y.wav",
            "path": str(audio),
            "url": "/media/y.wav",
        }
    )
    queue.set_now_playing({"trackId": "t1", "title": "old"})

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    bot._voice = voice
    bot._stop_requested = False

    async def _run():
        """Run _after_track with a mocked FFmpeg source.
        RU: Запускает _after_track с замоканным FFmpeg-источником.
        """
        bot._loop = asyncio.get_running_loop()
        with patch("bot.discord.FFmpegPCMAudio", return_value=object()):
            await bot._after_track()

    asyncio.run(_run())
    voice.play.assert_called_once()
    assert queue.snapshot()["nowPlaying"]["trackId"] == "t2"


def test_after_track_respects_stop(bot_pair):
    """_after_track does not auto-advance when stop was requested.
    RU: _after_track не продвигает очередь, если был запрошен stop.
    """
    bot, queue, _ = bot_pair
    queue.set_now_playing({"trackId": "t1"})
    bot._stop_requested = True
    bot._voice = MagicMock()
    asyncio.run(bot._after_track())
    assert bot._stop_requested is False
    assert queue.snapshot()["nowPlaying"] is None
    bot._voice.play.assert_not_called()
