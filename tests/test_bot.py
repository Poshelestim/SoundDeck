"""Discord bot helpers — offline unit tests with mocks (no live Discord)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot import DiscordBotService, _optional_int
from queue_service import QueueService
from sound_manager import SoundManager


@pytest.fixture
def bot_pair(tmp_library, monkeypatch):
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    upload_dir, db_path = tmp_library
    sounds = SoundManager(upload_dir=upload_dir, db_path=db_path)
    queue = QueueService()
    bot = DiscordBotService(queue=queue, sounds=sounds)
    return bot, queue, sounds


def test_optional_int():
    assert _optional_int(None) is None
    assert _optional_int("") is None
    assert _optional_int("  ") is None
    assert _optional_int("42") == 42


def test_disabled_without_token(bot_pair):
    bot, _, _ = bot_pair
    assert bot.enabled is False
    assert bot.client is None
    status = bot.status()
    assert status["enabled"] is False
    assert status["connected"] is False
    assert status["ready"] is False


def test_start_noop_without_token(bot_pair):
    bot, _, _ = bot_pair
    bot.start()
    assert bot._thread is None
    assert bot._loop is None
    assert bot.client is None


def test_join_raises_without_token(bot_pair):
    bot, _, _ = bot_pair
    with pytest.raises(RuntimeError, match="DISCORD_TOKEN"):
        bot.join(1, 2)


def test_skip_raises_without_token(bot_pair):
    bot, _, _ = bot_pair
    with pytest.raises(RuntimeError, match="DISCORD_TOKEN"):
        bot.skip()


def test_leave_without_loop_returns_status(bot_pair):
    bot, _, _ = bot_pair
    status = bot.leave()
    assert status["enabled"] is False


def test_defaults_from_env(tmp_library, monkeypatch):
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
        bot._loop = asyncio.get_running_loop()
        await bot._pump_queue()
        # Let the follow-up task for empty queue finish.
        await asyncio.sleep(0)

    asyncio.run(_run())
    voice.play.assert_not_called()
    assert queue.snapshot()["nowPlaying"] is None
    assert queue.snapshot()["queue"] == []


def test_stop_clears_queue_and_stops_voice(bot_pair):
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
        bot._loop = asyncio.get_running_loop()
        with patch("bot.discord.FFmpegPCMAudio", return_value=object()):
            await bot._after_track()

    asyncio.run(_run())
    voice.play.assert_called_once()
    assert queue.snapshot()["nowPlaying"]["trackId"] == "t2"


def test_after_track_respects_stop(bot_pair):
    bot, queue, _ = bot_pair
    queue.set_now_playing({"trackId": "t1"})
    bot._stop_requested = True
    bot._voice = MagicMock()
    asyncio.run(bot._after_track())
    assert bot._stop_requested is False
    assert queue.snapshot()["nowPlaying"] is None
    bot._voice.play.assert_not_called()
