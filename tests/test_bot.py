"""Discord bot helpers — offline unit tests with mocks (no live Discord).
RU: Хелперы Discord-бота — офлайн юнит-тесты с моками (без живого Discord).
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot import EMPTY_CHANNEL_LEAVE_GRACE_SEC, DiscordBotService, _optional_int
from queue_service import QueueService
from sound_manager import SoundManager


@pytest.fixture(autouse=True)
def _passthrough_pcm_volume(monkeypatch):
    """Default: PCMVolumeTransformer returns the FFmpeg source unchanged.
    RU: По умолчанию PCMVolumeTransformer возвращает FFmpeg-источник без изменений.

    Individual tests can still patch bot.discord.PCMVolumeTransformer to assert volume.
    RU: Отдельные тесты могут патчить bot.discord.PCMVolumeTransformer для проверки volume.
    """

    def _wrap(original, volume=1.0):
        """Pass the audio source through so play() mocks keep working.
        RU: Пропускает audio source, чтобы моки play() продолжали работать.
        """
        return original

    monkeypatch.setattr("bot.discord.PCMVolumeTransformer", _wrap)


@pytest.fixture
def bot_pair(tmp_library, monkeypatch):
    """Build a disabled DiscordBotService with temp library + queue.
    RU: Собирает выключенный DiscordBotService с временной библиотекой + очередью.
    """
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    upload_dir, db_path, _backgrounds_dir = tmp_library
    sounds = SoundManager(upload_dir=upload_dir, db_path=db_path)
    queue = QueueService()
    bot = DiscordBotService(queue=queue, sounds=sounds)
    return bot, queue, sounds


def test_optional_int():
    """Bug 2 helper: _optional_int parses ints and treats blanks/invalid as None.
    RU: Хелпер бага 2: _optional_int парсит int и трактует пустые/некорректные как None.
    """
    assert _optional_int(None) is None
    assert _optional_int("") is None
    assert _optional_int("  ") is None
    assert _optional_int("42") == 42
    assert _optional_int("abc") is None
    assert _optional_int("12.5") is None
    assert _optional_int(" 99 ") == 99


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
    upload_dir, db_path, _backgrounds_dir = tmp_library
    bot = DiscordBotService(
        queue=QueueService(),
        sounds=SoundManager(upload_dir=upload_dir, db_path=db_path),
    )
    assert bot.enabled is True
    assert bot.client is None  # still lazy until start()
    assert bot.default_guild_id == 111
    assert bot.default_channel_id == 222
    assert bot.status()["defaults"] == {"guildId": "111", "channelId": "222"}


def test_invalid_discord_env_ids_are_ignored(tmp_library, monkeypatch):
    """Bug 2: non-numeric DISCORD_* IDs must not crash DiscordBotService.__init__.
    RU: Баг 2: нечисловые DISCORD_* ID не должны ронять DiscordBotService.__init__.
    """
    monkeypatch.setenv("DISCORD_TOKEN", "unit-test-placeholder")
    monkeypatch.setenv("DISCORD_GUILD_ID", "abc")
    monkeypatch.setenv("DISCORD_VOICE_CHANNEL_ID", "not-a-number")
    upload_dir, db_path, _backgrounds_dir = tmp_library
    bot = DiscordBotService(
        queue=QueueService(),
        sounds=SoundManager(upload_dir=upload_dir, db_path=db_path),
    )
    assert bot.default_guild_id is None
    assert bot.default_channel_id is None
    assert bot.status()["defaults"] == {"guildId": None, "channelId": None}


def test_create_app_survives_invalid_discord_env(tmp_path, monkeypatch):
    """Bug 2: create_app must not crash when DISCORD_* IDs are non-numeric.
    RU: Баг 2: create_app не должен падать при нечисловых DISCORD_* ID.
    """
    import app as app_module

    monkeypatch.setenv("DISCORD_GUILD_ID", "abc")
    monkeypatch.setenv("DISCORD_VOICE_CHANNEL_ID", "xyz")
    flask_app = app_module.create_app(
        upload_dir=tmp_path / "uploads",
        db_path=tmp_path / "sounddeck.db",
        start_bot=False,
    )
    assert flask_app is not None
    assert app_module.bot.default_guild_id is None
    assert app_module.bot.default_channel_id is None


def test_pump_queue_plays_with_mocked_voice(bot_pair, tmp_path):
    """_pump_queue plays via FFmpegPCMAudio wrapped in PCMVolumeTransformer.
    RU: _pump_queue играет через FFmpegPCMAudio, обёрнутый в PCMVolumeTransformer.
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
            "volume": 1.0,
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
        wrapped = object()
        with patch("bot.discord.FFmpegPCMAudio", return_value=fake_source) as ffmpeg:
            with patch(
                "bot.discord.PCMVolumeTransformer",
                return_value=wrapped,
            ) as volume_xform:
                await bot._pump_queue()
        return ffmpeg, volume_xform, fake_source, wrapped

    ffmpeg, volume_xform, fake_source, wrapped = asyncio.run(_run())
    ffmpeg.assert_called_once_with(
        str(audio),
        before_options="-nostdin",
        options="-vn",
    )
    volume_xform.assert_called_once_with(fake_source, volume=1.0)
    voice.play.assert_called_once()
    assert voice.play.call_args.args[0] is wrapped
    assert queue.snapshot()["nowPlaying"]["trackId"] == "t1"
    assert queue.snapshot()["queue"] == []


def test_pump_queue_stamps_duration_progress(bot_pair, tmp_path, monkeypatch):
    """Play start probes duration and stamps nowPlaying timing for status polls.
    RU: Старт play зондирует duration и штампует тайминг nowPlaying для опроса status.
    """
    bot, queue, _ = bot_pair
    audio = tmp_path / "timed.wav"
    audio.write_bytes(b"RIFF....WAVE")
    queue.enqueue(
        {
            "id": "t-time",
            "nickname": "Timed",
            "filename": "timed.wav",
            "path": str(audio),
            "url": "/media/timed.wav",
            "volume": 1.0,
        }
    )

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    bot._voice = voice
    bot._stop_requested = False

    monkeypatch.setattr("bot.probe_duration_seconds", lambda path: 75.0)
    fixed_now = 1_700_000_000.0
    monkeypatch.setattr("bot.time.time", lambda: fixed_now)
    monkeypatch.setattr("queue_service.time.time", lambda: fixed_now)

    async def _run():
        """Pump one track with a mocked duration probe.
        RU: Качает один трек с замоканным зондом duration.
        """
        bot._loop = asyncio.get_running_loop()
        with patch("bot.discord.FFmpegPCMAudio", return_value=object()):
            with patch("bot.discord.PCMVolumeTransformer", return_value=object()):
                await bot._pump_queue()

    asyncio.run(_run())
    snap = queue.snapshot()
    np = snap["nowPlaying"]
    assert np["trackId"] == "t-time"
    assert np["durationSec"] == 75.0
    assert np["startedAt"] == fixed_now
    assert np["elapsedSec"] == pytest.approx(0.0)
    assert snap["progress"]["durationSec"] == 75.0
    assert bot.status()["progress"]["elapsedSec"] == pytest.approx(0.0)


def test_pump_queue_applies_saved_track_volume(bot_pair, tmp_path, wav_file_storage):
    """Discord play uses the library track volume via PCMVolumeTransformer.
    RU: Discord play берёт громкость трека из библиотеки через PCMVolumeTransformer.
    """
    bot, queue, sounds = bot_pair
    track = sounds.add_track(wav_file_storage("loud.wav"), nickname="Loud")
    sounds.update_volume(track["id"], 1.5)
    queue.enqueue(sounds.get_track(track["id"]))

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    bot._voice = voice
    bot._stop_requested = False

    async def _run():
        """Pump one track and capture PCMVolumeTransformer volume kwarg.
        RU: Качает один трек и фиксирует volume у PCMVolumeTransformer.
        """
        bot._loop = asyncio.get_running_loop()
        with patch("bot.discord.FFmpegPCMAudio", return_value=object()):
            with patch(
                "bot.discord.PCMVolumeTransformer",
                return_value=object(),
            ) as volume_xform:
                await bot._pump_queue()
        return volume_xform

    volume_xform = asyncio.run(_run())
    assert volume_xform.call_args.kwargs["volume"] == pytest.approx(1.5)


def test_pump_autofills_empty_queue_when_enabled(bot_pair, wav_file_storage):
    """Idle pump with empty pending auto-fills then plays the first track (SOU-32).
    RU: Idle pump при пустом pending автозаполняет и играет первый трек (SOU-32).

    Disabled setting must leave the queue empty and not call voice.play.
    RU: Выключенная настройка оставляет очередь пустой и не вызывает voice.play.
    """
    bot, queue, sounds = bot_pair
    track = sounds.add_track(wav_file_storage("auto.wav"), nickname="Auto")
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    bot._voice = voice
    bot._stop_requested = False

    async def _run_disabled():
        """Pump with auto-fill off — should idle with nothing to play.
        RU: Pump при выкл. auto-fill — простой без воспроизведения.
        """
        bot._loop = asyncio.get_running_loop()
        await bot._pump_queue()

    asyncio.run(_run_disabled())
    voice.play.assert_not_called()
    assert queue.pending_count() == 0
    assert queue.snapshot()["nowPlaying"] is None

    sounds.set_auto_fill_queue(True)
    queue_service_max = queue.max_size

    async def _run_enabled():
        """Pump with auto-fill on — fills then plays head.
        RU: Pump при вкл. auto-fill — заполняет и играет голову.
        """
        bot._loop = asyncio.get_running_loop()
        with patch("bot.discord.FFmpegPCMAudio", return_value=object()):
            with patch("bot.discord.PCMVolumeTransformer", return_value=object()):
                await bot._pump_queue()

    asyncio.run(_run_enabled())
    voice.play.assert_called_once()
    snap = queue.snapshot()
    assert snap["nowPlaying"]["trackId"] == track["id"]
    # Disabled bot (no token): pop notify does not top-up; pending empty, NP set.
    # RU: Выключенный бот (без токена): notify от pop не дозаполняет; pending пуст, NP есть.
    assert snap["queue"] == []
    assert queue_service_max == 15


def test_queue_change_autofills_while_playing(bot_pair, wav_file_storage):
    """Clearing pending mid-track with auto-fill on must top up without waiting for stall.
    RU: Clear pending mid-track при вкл. auto-fill дозаполняет, не дожидаясь stall.
    """
    bot, queue, sounds = bot_pair
    bot.token = "unit-test-placeholder"
    sounds.add_track(wav_file_storage("a.wav"), nickname="A")
    sounds.add_track(wav_file_storage("b.wav"), nickname="B")
    sounds.set_auto_fill_queue(True)
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = True
    voice.is_paused.return_value = False
    bot._voice = voice
    bot._loop = object()
    bot._ready.set()
    bot._stop_requested = False

    # Seed then clear: clear's notify → _on_queue_change tops up to 1 while still "playing".
    # RU: Заполняем и clear: notify от clear → _on_queue_change добирает до 1 при "playing".
    queue.enqueue(sounds.list_tracks()[0])
    assert queue.pending_count() == 1
    queue.clear(clear_now_playing=False)
    assert queue.pending_count() == 1
    voice.play.assert_not_called()


def test_request_autofill_fills_and_nudges_when_idle(bot_pair, wav_file_storage):
    """request_autofill enqueues when enabled and schedules pump while idle in VC.
    RU: request_autofill ставит треки при вкл и планирует pump в idle VC.
    """
    bot, queue, sounds = bot_pair
    bot.token = "unit-test-placeholder"
    sounds.add_track(wav_file_storage("wake.wav"), nickname="Wake")
    sounds.set_auto_fill_queue(True)
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    bot._voice = voice
    bot._stop_requested = False

    scheduled = []

    def _capture_schedule():
        scheduled.append(1)

    bot._schedule_pump = _capture_schedule  # type: ignore[method-assign]
    bot._loop = object()
    bot._ready.set()

    filled = bot.request_autofill()
    assert filled == 1
    assert queue.pending_count() == 1
    # enqueue notify + nudge may each schedule once under the test double.
    # RU: notify от enqueue и nudge могут каждый раз запланировать под тестовым double.
    assert len(scheduled) >= 1


def test_stop_clear_does_not_arm_wake_for_autofill(bot_pair, wav_file_storage):
    """Stop's own queue clear must not set _wake_after_stop (avoids autofill restart).
    RU: clear от Stop не должен ставить _wake_after_stop (без рестарта через autofill).
    """
    bot, queue, sounds = bot_pair
    bot.token = "unit-test-placeholder"
    sounds.add_track(wav_file_storage("x.wav"), nickname="X")
    sounds.set_auto_fill_queue(True)
    queue.enqueue(sounds.list_tracks()[0])
    bot._loop = object()
    bot._ready.set()
    bot._stop_requested = True
    bot._wake_after_stop = False
    queue.clear(clear_now_playing=True)
    bot._on_queue_change()
    assert bot._wake_after_stop is False
    assert queue.pending_count() == 0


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
    """_after_track does not auto-advance when stop was requested and queue is empty.
    RU: _after_track не продвигает очередь, если был stop и очередь пуста.
    """
    bot, queue, _ = bot_pair
    queue.set_now_playing({"trackId": "t1"})
    bot._stop_requested = True
    bot._voice = MagicMock()
    asyncio.run(bot._after_track())
    assert bot._stop_requested is False
    assert queue.snapshot()["nowPlaying"] is None
    bot._voice.play.assert_not_called()


def test_release_current_for_delete_waits_for_after_before_returning(bot_pair, tmp_path):
    """Delete release stops voice, waits for after/FFmpeg cleanup, and does not pump yet.
    RU: Release при delete останавливает voice, ждёт after/FFmpeg и пока не качает очередь.

    Asserts order: remove_track → stop → after → return, with no voice.play of deleted id.
    RU: Порядок: remove_track → stop → after → return, без voice.play удалённого id.
    """
    bot, queue, _ = bot_pair
    audio = tmp_path / "held.wav"
    audio.write_bytes(b"RIFF")
    track = {
        "id": "held",
        "nickname": "Held",
        "filename": "held.wav",
        "path": str(audio),
        "url": "/media/held.wav",
    }
    queue.enqueue(track)
    queue.pop_next()
    queue.enqueue(track)  # same id still next — must not be reopened before unlink

    order: list[str] = []
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = True
    voice.is_paused.return_value = False

    async def _run():
        """Drive release_current_for_delete with a stop that fires after.
        RU: Запускает release_current_for_delete, где stop вызывает after.
        """
        bot._loop = asyncio.get_running_loop()
        bot._voice = voice
        bot._ready.set()

        def _stop():
            """Simulate discord.py stop → after callback on the bot loop.
            RU: Симулирует stop discord.py → after-колбэк на loop бота.
            """
            order.append("stop")
            voice.is_playing.return_value = False

            async def _fire_after():
                """Run _after_track as the voice after-callback would.
                RU: Выполняет _after_track, как это сделал бы after-колбэк voice.
                """
                order.append("after")
                await bot._after_track()

            asyncio.get_running_loop().create_task(_fire_after())

        voice.stop.side_effect = _stop
        with patch("bot.discord.FFmpegPCMAudio") as ffmpeg:
            await bot._release_current_for_delete("held")
            order.append("release_done")
        return ffmpeg

    ffmpeg = asyncio.run(_run())
    assert order == ["stop", "after", "release_done"]
    # Current-track release keeps hold for the Flask unlink window; only nudge clears it.
    # RU: Release текущего держит hold на окно Flask unlink; снимает только nudge.
    assert bot._hold_advance is True

    def _drop_coro(coro, _loop):
        """Close scheduled pump coroutines in sync unit tests.
        RU: Закрывает запланированные pump-корутины в sync unit-тестах.
        """
        coro.close()
        return MagicMock()

    with patch("bot.asyncio.run_coroutine_threadsafe", side_effect=_drop_coro):
        bot.nudge_playback()
    assert bot._hold_advance is False
    ffmpeg.assert_not_called()
    voice.play.assert_not_called()
    snap = queue.snapshot()
    assert snap["nowPlaying"] is None
    # Same-id duplicates removed before wait so after cannot reopen the file.
    # RU: Дубликаты того же id убраны до wait, чтобы after не открыл файл снова.
    assert snap["queue"] == []


def test_release_current_for_delete_does_not_double_clear_then_play_same_id(
    bot_pair, tmp_path
):
    """Deleting current when same id is next must not pump that id during release.
    RU: Удаление текущего, когда тот же id следующий, не должно качать этот id во время release.

    Asserts hold_advance blocks after from pumping; remaining other tracks stay queued.
    RU: Проверяет, что hold_advance не даёт after качать; другие треки остаются в очереди.
    """
    bot, queue, _ = bot_pair
    held = tmp_path / "a.wav"
    other = tmp_path / "b.wav"
    held.write_bytes(b"RIFF")
    other.write_bytes(b"RIFF")
    queue.set_now_playing(
        {
            "itemId": "np",
            "trackId": "a",
            "title": "A",
            "filename": "a.wav",
            "path": str(held),
        }
    )
    queue.enqueue(
        {
            "id": "a",
            "nickname": "A",
            "filename": "a.wav",
            "path": str(held),
            "url": "/media/a.wav",
        }
    )
    queue.enqueue(
        {
            "id": "b",
            "nickname": "B",
            "filename": "b.wav",
            "path": str(other),
            "url": "/media/b.wav",
        }
    )

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = True
    voice.is_paused.return_value = False
    clears: list[str] = []

    real_clear = queue.clear_now_playing

    def _clear_now_playing():
        """Count clear_now_playing calls during release/after.
        RU: Считает вызовы clear_now_playing во время release/after.
        """
        clears.append("clear")
        return real_clear()

    queue.clear_now_playing = _clear_now_playing  # type: ignore[method-assign]

    async def _run():
        """Release track a while b remains queued; after must not play a or b yet.
        RU: Release трека a, пока b в очереди; after ещё не должен играть a или b.
        """
        bot._loop = asyncio.get_running_loop()
        bot._voice = voice

        def _stop():
            """Fire after while hold_advance is set.
            RU: Вызывает after, пока установлен hold_advance.
            """
            voice.is_playing.return_value = False
            asyncio.get_running_loop().create_task(bot._after_track())

        voice.stop.side_effect = _stop
        with patch("bot.discord.FFmpegPCMAudio") as ffmpeg:
            await bot._release_current_for_delete("a")
        return ffmpeg

    ffmpeg = asyncio.run(_run())
    ffmpeg.assert_not_called()
    voice.play.assert_not_called()
    snap = queue.snapshot()
    assert snap["nowPlaying"] is None
    assert [i["trackId"] for i in snap["queue"]] == ["b"]
    # remove_track + after clear_now_playing; must not thrash/clear during a pumped play.
    # RU: remove_track + after clear_now_playing; без thrash/clear во время pump play.
    assert len(clears) <= 2


def test_after_track_wakes_enqueue_missed_during_stop(bot_pair, tmp_path):
    """After Stop, an enqueue during _stop_requested still starts once after clears.
    RU: После Stop enqueue во время _stop_requested всё равно стартует, когда after снимет флаг.

    Simulates Stop→enqueue race: wake is remembered and pumped when stop clears.
    RU: Симулирует гонку Stop→enqueue: wake запоминается и качается при снятии stop.
    """
    bot, queue, _ = bot_pair
    audio = tmp_path / "next.wav"
    audio.write_bytes(b"RIFF")

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    bot._voice = voice
    bot._stop_requested = True
    bot._wake_after_stop = True  # enqueue notify while Stop gated the pump
    queue.enqueue(
        {
            "id": "next",
            "nickname": "Next",
            "filename": "next.wav",
            "path": str(audio),
            "url": "/media/next.wav",
        }
    )

    async def _run():
        """Clear stop via _after_track and assert the remembered wake pumps.
        RU: Снимает stop через _after_track и проверяет, что запомненный wake качает.
        """
        bot._loop = asyncio.get_running_loop()
        fake_source = object()
        with patch("bot.discord.FFmpegPCMAudio", return_value=fake_source) as ffmpeg:
            await bot._after_track()
        return ffmpeg, fake_source

    ffmpeg, fake_source = asyncio.run(_run())
    assert bot._stop_requested is False
    assert bot._wake_after_stop is False
    ffmpeg.assert_called_once_with(
        str(audio),
        before_options="-nostdin",
        options="-vn",
    )
    voice.play.assert_called_once()
    assert voice.play.call_args.args[0] is fake_source
    assert queue.snapshot()["nowPlaying"]["trackId"] == "next"


def test_on_queue_change_records_wake_while_stopped(bot_pair):
    """_on_queue_change during Stop sets _wake_after_stop only when pending exists.
    RU: _on_queue_change во время Stop ставит _wake_after_stop только если есть pending.
    """
    bot, queue, _ = bot_pair
    bot.token = "unit-test-placeholder"  # enable listener path
    bot._loop = object()  # truthy stand-in; pump must not be scheduled
    bot._ready.set()
    bot._stop_requested = True
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    bot._voice = voice

    # Empty pending (Stop's own clear): must NOT arm wake — avoids autofill restart.
    # RU: Пустой pending (clear от Stop): wake НЕ ставим — без рестарта через autofill.
    with patch("bot.asyncio.run_coroutine_threadsafe") as schedule:
        bot._on_queue_change()
    assert bot._wake_after_stop is False
    schedule.assert_not_called()

    queue.enqueue(
        {
            "id": "pending-during-stop",
            "nickname": "Later",
            "filename": "later.wav",
            "path": "/tmp/later.wav",
            "url": "/media/later.wav",
        }
    )
    with patch("bot.asyncio.run_coroutine_threadsafe") as schedule:
        bot._on_queue_change()
    assert bot._wake_after_stop is True
    schedule.assert_not_called()


def test_on_queue_change_records_wake_while_hold_advance(bot_pair):
    """_on_queue_change during delete hold records deferred wake when pending exists.
    RU: _on_queue_change во время hold delete запоминает deferred wake при наличии pending.
    """
    bot, queue, _ = bot_pair
    bot.token = "unit-test-placeholder"
    bot._loop = object()
    bot._ready.set()
    bot._hold_advance = True
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    bot._voice = voice

    with patch("bot.asyncio.run_coroutine_threadsafe") as schedule:
        bot._on_queue_change()
    assert bot._wake_after_stop is False
    schedule.assert_not_called()

    queue.enqueue(
        {
            "id": "pending-during-hold",
            "nickname": "Held",
            "filename": "held.wav",
            "path": "/tmp/held.wav",
            "url": "/media/held.wav",
        }
    )
    with patch("bot.asyncio.run_coroutine_threadsafe") as schedule:
        bot._on_queue_change()
    assert bot._wake_after_stop is True
    schedule.assert_not_called()


def test_schedule_pump_uses_create_task_on_same_loop(bot_pair):
    """_schedule_pump on the bot loop must create_task, not run_coroutine_threadsafe.
    RU: _schedule_pump на bot loop должен create_task, а не run_coroutine_threadsafe.

    Re-entrant notify from pop_next/clear_now_playing used to call
    run_coroutine_threadsafe from the loop thread and block voice heartbeats.
    RU: Реентерабельный notify из pop_next/clear_now_playing вызывал
    run_coroutine_threadsafe из потока loop и глушил voice heartbeat.
    """
    bot, _queue, _ = bot_pair
    loop = MagicMock()
    bot._loop = loop
    with patch("bot.asyncio.get_running_loop", return_value=loop):
        with patch("bot.asyncio.run_coroutine_threadsafe") as schedule:
            bot._schedule_pump()
            schedule.assert_not_called()
    loop.create_task.assert_called_once()
    loop.create_task.call_args.args[0].close()


def test_schedule_pump_uses_threadsafe_off_loop(bot_pair):
    """_schedule_pump from a non-loop thread uses run_coroutine_threadsafe.
    RU: _schedule_pump вне loop-потока использует run_coroutine_threadsafe.
    """
    bot, _queue, _ = bot_pair
    bot._loop = MagicMock()
    with patch("bot.asyncio.get_running_loop", side_effect=RuntimeError):
        with patch("bot.asyncio.run_coroutine_threadsafe") as schedule:
            bot._schedule_pump()
            schedule.assert_called_once()
    schedule_coro = schedule.call_args.args[0]
    schedule_coro.close()


def test_schedule_pump_coalesces_pending_tasks(bot_pair):
    """Repeated _schedule_pump while one is pending must not spawn more tasks.
    RU: Повторный _schedule_pump при уже pending не должен плодить задачи.
    """
    bot, _queue, _ = bot_pair
    loop = MagicMock()
    bot._loop = loop
    with patch("bot.asyncio.get_running_loop", return_value=loop):
        with patch("bot.asyncio.run_coroutine_threadsafe") as schedule:
            bot._schedule_pump()
            bot._schedule_pump()
            bot._schedule_pump()
            schedule.assert_not_called()
    assert loop.create_task.call_count == 1
    loop.create_task.call_args.args[0].close()
    assert bot._pump_scheduled is True


def test_release_does_not_stop_already_advanced_next_track(bot_pair, tmp_path):
    """Stale delete of track A must not stop voice when nowPlaying is already B.
    RU: Устаревший delete трека A не должен стопать voice, если nowPlaying уже B.

    Simulates natural end advancing A→B before release(A) runs (Flask was_current race).
    RU: Симулирует natural end A→B до release(A) (гонка Flask was_current).
    """
    bot, queue, _ = bot_pair
    a_path = tmp_path / "a.wav"
    b_path = tmp_path / "b.wav"
    a_path.write_bytes(b"RIFF")
    b_path.write_bytes(b"RIFF")

    # Queue still has a leftover copy of A; B is already now-playing.
    # RU: В очереди ещё копия A; B уже now-playing.
    queue.enqueue(
        {
            "id": "a",
            "nickname": "A",
            "filename": "a.wav",
            "path": str(a_path),
            "url": "/media/a.wav",
        }
    )
    queue.set_now_playing(
        {
            "itemId": "np-b",
            "trackId": "b",
            "title": "B",
            "filename": "b.wav",
            "path": str(b_path),
        }
    )

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = True
    voice.is_paused.return_value = False

    async def _run():
        """Release A while B is current; stop must not be called.
        RU: Release A, пока текущий B; stop не должен вызываться.
        """
        bot._loop = asyncio.get_running_loop()
        bot._voice = voice
        bot._ready.set()
        with patch("bot.discord.FFmpegPCMAudio") as ffmpeg:
            await bot._release_current_for_delete("a")
        return ffmpeg

    ffmpeg = asyncio.run(_run())
    voice.stop.assert_not_called()
    ffmpeg.assert_not_called()
    voice.play.assert_not_called()
    # Stale delete must not leave hold set (B must be able to advance).
    # RU: Устаревший delete не должен оставлять hold (B должен иметь возможность продвинуться).
    assert bot._hold_advance is False
    snap = queue.snapshot()
    assert snap["nowPlaying"]["trackId"] == "b"
    assert snap["queue"] == []  # leftover A copies removed; B left playing


def test_after_track_clears_stop_requested_under_delete_hold(bot_pair):
    """Regression: Stop during delete hold must not sticky-gate future playback.

    Why: voice.stop() from Stop while _hold_advance is set runs _after_track's hold
    branch, which used to return without clearing _stop_requested. After release/nudge
    lifted hold, pumps stayed gated until a manual Join — soft deadlock.

    Checks: after under hold+stop → _stop_requested False; hold still True (nudge's job);
    _wake_after_stop True so a pending item is remembered.
    RU: Регрессия: Stop во время delete-hold не должен залипать gate будущего playback.

    Зачем: voice.stop() от Stop при _hold_advance заходит в hold-ветку _after_track, которая
    раньше выходила без сброса _stop_requested. После снятия hold release/nudge pump’ы
    оставались закрытыми до ручного Join — soft deadlock.

    Проверяет: after при hold+stop → _stop_requested False; hold ещё True (это работа nudge);
    _wake_after_stop True, чтобы pending элемент запомнился.
    """
    bot, queue, _ = bot_pair
    bot._hold_advance = True
    bot._stop_requested = True
    queue.enqueue(
        {
            "id": "later",
            "nickname": "Later",
            "filename": "later.wav",
            "path": "later.wav",
            "url": "/media/later.wav",
        }
    )

    async def _run():
        """Fire after under hold+stop and assert stop gate clears.
        RU: Вызывает after при hold+stop и проверяет снятие stop-gate.
        """
        bot._loop = asyncio.get_running_loop()
        await bot._after_track()

    asyncio.run(_run())
    assert bot._stop_requested is False
    assert bot._hold_advance is True  # hold cleared only by nudge after unlink
    assert bot._wake_after_stop is True  # pending item remembered for post-hold nudge


def test_release_sets_hold_before_remove_track(bot_pair, tmp_path):
    """_hold_advance must be True before remove_track notifies listeners.
    RU: _hold_advance должен быть True до того, как remove_track уведомит слушателей.
    """
    bot, queue, _ = bot_pair
    audio = tmp_path / "held.wav"
    audio.write_bytes(b"RIFF")
    queue.set_now_playing(
        {
            "itemId": "np",
            "trackId": "held",
            "title": "Held",
            "filename": "held.wav",
            "path": str(audio),
        }
    )

    seen_hold: list[bool] = []

    def _listener():
        """Capture hold flag at the moment remove_track notifies.
        RU: Фиксирует флаг hold в момент notify от remove_track.
        """
        seen_hold.append(bot._hold_advance)

    queue.add_listener(_listener)

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = True
    voice.is_paused.return_value = False

    async def _run():
        """Release while capturing hold during remove_track notify.
        RU: Release с фиксацией hold во время notify remove_track.
        """
        bot._loop = asyncio.get_running_loop()
        bot._voice = voice

        def _stop():
            """Fire after while hold is set.
            RU: Вызывает after, пока hold установлен.
            """
            voice.is_playing.return_value = False
            asyncio.get_running_loop().create_task(bot._after_track())

        voice.stop.side_effect = _stop
        with patch("bot.discord.FFmpegPCMAudio"):
            await bot._release_current_for_delete("held")

    asyncio.run(_run())
    assert seen_hold  # remove_track notified
    assert all(seen_hold)  # hold was already True on every notify during release
    assert bot._hold_advance is True  # current release keeps hold for unlink


def test_release_idle_current_keeps_hold_until_nudge(bot_pair, tmp_path):
    """Regression: idle current release still holds advance until nudge.

    Why: even when voice is not playing/paused, nowPlaying can still name the track
    being deleted (gap between tracks). Release must clear that marker, skip stop,
    but keep _hold_advance until Flask finishes unlink and calls nudge_playback.

    Checks: no voice.stop; hold True after release; nowPlaying None; nudge → hold False.
    RU: Регрессия: release idle current всё равно держит advance до nudge.

    Зачем: даже если voice не playing/paused, nowPlaying может ещё указывать на
    удаляемый трек (разрыв между треками). Release должен сбросить маркер, не звать
    stop, но держать _hold_advance, пока Flask не закончит unlink и не вызовет nudge_playback.

    Проверяет: voice.stop не вызван; hold True после release; nowPlaying None;
    nudge → hold False.
    """
    bot, queue, _ = bot_pair
    audio = tmp_path / "idle.wav"
    audio.write_bytes(b"RIFF")
    queue.set_now_playing(
        {
            "itemId": "np",
            "trackId": "idle",
            "title": "Idle",
            "filename": "idle.wav",
            "path": str(audio),
        }
    )

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False

    async def _run():
        """Release idle current and assert hold stays for unlink.
        RU: Release idle current и проверяет, что hold остаётся для unlink.
        """
        bot._loop = asyncio.get_running_loop()
        bot._voice = voice
        bot._ready.set()
        await bot._release_current_for_delete("idle")

    asyncio.run(_run())
    voice.stop.assert_not_called()
    assert bot._hold_advance is True
    assert queue.snapshot()["nowPlaying"] is None

    def _drop_coro(coro, _loop):
        """Close scheduled pump coroutines in sync unit tests.
        RU: Закрывает запланированные pump-корутины в sync unit-тестах.
        """
        coro.close()
        return MagicMock()

    with patch("bot.asyncio.run_coroutine_threadsafe", side_effect=_drop_coro):
        bot.nudge_playback()
    assert bot._hold_advance is False


def test_hold_blocks_pump_until_nudge_plays_pending(bot_pair, tmp_path):
    """Regression: hold gates _pump_queue; nudge clears hold and allows play.

    Why: during the unlink window after releasing the current track, a queue notify
    must not start FFmpeg on any path (including a re-enqueued same file). Hold should
    defer the wake; nudge_playback clears hold and the next pump may play.

    Checks: _pump_queue under hold → no FFmpeg/play, wake remembered; after nudge,
    pump plays the pending track once.
    RU: Регрессия: hold блокирует _pump_queue; nudge снимает hold и разрешает play.

    Зачем: в окне unlink после release текущего трека notify очереди не должен
    запускать FFmpeg ни по какому пути (включая повторный enqueue того же файла).
    Hold откладывает wake; nudge_playback снимает hold, и следующий pump может играть.

    Проверяет: _pump_queue под hold → нет FFmpeg/play, wake запомнен; после nudge
    pump один раз играет ожидающий трек.
    """
    bot, queue, _ = bot_pair
    audio = tmp_path / "next.wav"
    audio.write_bytes(b"RIFF")
    queue.enqueue(
        {
            "id": "next",
            "nickname": "Next",
            "filename": "next.wav",
            "path": str(audio),
            "url": "/media/next.wav",
        }
    )

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False

    def _mark_playing(*_a, **_k):
        """After play(), report busy so a re-entrant pump does not pop empty.
        RU: После play() считаемся busy, чтобы реентерабельный pump не сделал empty pop.
        """
        voice.is_playing.return_value = True

    voice.play.side_effect = _mark_playing
    bot._voice = voice
    bot.token = "unit-test-placeholder"
    bot._ready.set()
    bot._hold_advance = True

    async def _run():
        """Pump under hold (no-op), then nudge and pump the pending item.
        RU: Pump под hold (no-op), затем nudge и pump ожидающего элемента.
        """
        bot._loop = asyncio.get_running_loop()
        fake_source = object()
        with patch("bot.discord.FFmpegPCMAudio", return_value=fake_source) as ffmpeg:
            await bot._pump_queue()
            assert bot._hold_advance is True
            assert bot._wake_after_stop is True
            voice.play.assert_not_called()
            ffmpeg.assert_not_called()

            # On the bot loop, nudge uses create_task — drop it; we pump inline below.
            # RU: На bot loop nudge идёт через create_task — дропаем; ниже pump inline.
            def _drop_task(coro):
                """Close the scheduled pump; we await _pump_queue inline below.
                RU: Закрывает запланированный pump; ниже await _pump_queue inline.
                """
                coro.close()
                return MagicMock()

            with patch.object(bot._loop, "create_task", side_effect=_drop_task) as schedule:
                with patch("bot.asyncio.run_coroutine_threadsafe") as threadsafe:
                    bot.nudge_playback()
                    schedule.assert_called_once()
                    threadsafe.assert_not_called()
            assert bot._hold_advance is False
            await bot._pump_queue()
        return ffmpeg, fake_source

    ffmpeg, fake_source = asyncio.run(_run())
    assert bot._hold_advance is False
    ffmpeg.assert_called_once_with(
        str(audio),
        before_options="-nostdin",
        options="-vn",
    )
    voice.play.assert_called_once()
    assert voice.play.call_args.args[0] is fake_source
    assert queue.snapshot()["nowPlaying"]["trackId"] == "next"


def test_stop_under_hold_then_nudge_pumps_pending(bot_pair, tmp_path):
    """Regression: full Stop→hold→nudge path resumes pending playback.

    Why: clearing sticky _stop_requested alone is not enough — after hold lifts,
    nudge must be able to pump remaining queue items without requiring Join.

    Checks: after under hold+stop clears stop and remembers wake; nudge clears hold;
    subsequent pump plays the pending track; stop stays False.
    RU: Регрессия: полный путь Stop→hold→nudge возобновляет pending playback.

    Зачем: одного сброса sticky _stop_requested мало — после снятия hold nudge должен
    уметь качать оставшиеся элементы очереди без Join.

    Проверяет: after при hold+stop снимает stop и помнит wake; nudge снимает hold;
    следующий pump играет pending трек; stop остаётся False.
    """
    bot, queue, _ = bot_pair
    audio = tmp_path / "after-stop.wav"
    audio.write_bytes(b"RIFF")
    queue.enqueue(
        {
            "id": "after-stop",
            "nickname": "AfterStop",
            "filename": "after-stop.wav",
            "path": str(audio),
            "url": "/media/after-stop.wav",
        }
    )

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False

    def _mark_playing(*_a, **_k):
        """After play(), report busy so a re-entrant pump does not pop empty.
        RU: После play() считаемся busy, чтобы реентерабельный pump не сделал empty pop.
        """
        voice.is_playing.return_value = True

    voice.play.side_effect = _mark_playing
    bot._voice = voice
    bot.token = "unit-test-placeholder"
    bot._ready.set()
    bot._hold_advance = True
    bot._stop_requested = True

    async def _run():
        """after under hold clears stop; nudge then pumps the pending track.
        RU: after под hold снимает stop; nudge затем качает ожидающий трек.
        """
        bot._loop = asyncio.get_running_loop()
        fake_source = object()
        with patch("bot.discord.FFmpegPCMAudio", return_value=fake_source) as ffmpeg:
            await bot._after_track()
            assert bot._stop_requested is False
            assert bot._hold_advance is True
            assert bot._wake_after_stop is True

            def _drop_task(coro):
                """Close the scheduled pump; we await _pump_queue inline below.
                RU: Закрывает запланированный pump; ниже await _pump_queue inline.
                """
                coro.close()
                return MagicMock()

            with patch.object(bot._loop, "create_task", side_effect=_drop_task) as schedule:
                with patch("bot.asyncio.run_coroutine_threadsafe") as threadsafe:
                    bot.nudge_playback()
                    schedule.assert_called_once()
                    threadsafe.assert_not_called()
            assert bot._hold_advance is False
            await bot._pump_queue()
        return ffmpeg, fake_source

    ffmpeg, fake_source = asyncio.run(_run())
    assert bot._hold_advance is False
    assert bot._stop_requested is False
    ffmpeg.assert_called_once_with(
        str(audio),
        before_options="-nostdin",
        options="-vn",
    )
    voice.play.assert_called_once()
    assert voice.play.call_args.args[0] is fake_source
    assert queue.snapshot()["nowPlaying"]["trackId"] == "after-stop"


def test_count_humans_ignores_bots(bot_pair):
    """Human counter skips bot members (including our own bot).
    RU: Счётчик людей пропускает ботов (включая нашего бота).
    """
    bot, _, _ = bot_pair
    human = MagicMock(bot=False)
    other_bot = MagicMock(bot=True)
    channel = MagicMock()
    channel.members = [human, other_bot, MagicMock(bot=True)]
    assert bot._count_humans_in_channel(channel) == 1
    assert bot._count_humans_in_channel(None) == 0
    empty = MagicMock()
    empty.members = [other_bot]
    assert bot._count_humans_in_channel(empty) == 0


def test_leave_if_channel_empty_disconnects_when_no_humans(bot_pair, monkeypatch):
    """Auto-Leave runs after grace when the VC has zero non-bot humans.
    RU: Auto-Leave срабатывает после grace, когда в VC нет людей (не ботов).
    """
    monkeypatch.setattr("bot.EMPTY_CHANNEL_LEAVE_GRACE_SEC", 0.01)
    bot, queue, _ = bot_pair
    queue.enqueue(
        {
            "id": "t-empty",
            "nickname": "X",
            "filename": "x.wav",
            "path": "/tmp/x.wav",
            "url": "/media/x.wav",
        }
    )
    channel = MagicMock()
    channel.id = 42
    channel.members = [MagicMock(bot=True)]  # only bots
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    voice.channel = channel
    voice.disconnect = AsyncMock()
    bot._voice = voice
    bot._guild_id = 1
    bot._channel_id = 42

    async def _run() -> None:
        """Schedule empty check and wait for Leave.
        RU: Планирует empty check и ждёт Leave.
        """
        bot._schedule_empty_leave_check()
        assert bot._empty_leave_task is not None
        await bot._empty_leave_task

    asyncio.run(_run())
    voice.disconnect.assert_awaited_once()
    assert bot._voice is None
    assert bot._guild_id is None
    assert queue.snapshot()["queue"] == []
    assert bot._empty_leave_task is None


def test_leave_if_channel_empty_stays_when_human_present(bot_pair, monkeypatch):
    """Auto-Leave stays connected when at least one human remains.
    RU: Auto-Leave остаётся в канале, если есть хотя бы один человек.
    """
    monkeypatch.setattr("bot.EMPTY_CHANNEL_LEAVE_GRACE_SEC", 0.01)
    bot, _, _ = bot_pair
    channel = MagicMock()
    channel.id = 42
    channel.members = [MagicMock(bot=False), MagicMock(bot=True)]
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    voice.channel = channel
    voice.disconnect = AsyncMock()
    bot._voice = voice
    bot._guild_id = 1
    bot._channel_id = 42

    async def _run() -> None:
        """Run empty check; voice must stay connected.
        RU: Запускает empty check; voice должен остаться подключённым.
        """
        bot._schedule_empty_leave_check()
        await bot._empty_leave_task

    asyncio.run(_run())
    voice.disconnect.assert_not_awaited()
    assert bot._voice is voice
    assert bot._guild_id == 1


def test_empty_leave_check_is_debounced(bot_pair, monkeypatch):
    """A newer schedule cancels the previous pending empty-Leave task.
    RU: Новый schedule отменяет предыдущую pending empty-Leave задачу.
    """
    monkeypatch.setattr("bot.EMPTY_CHANNEL_LEAVE_GRACE_SEC", 0.05)
    bot, _, _ = bot_pair
    channel = MagicMock()
    channel.id = 7
    channel.members = [MagicMock(bot=True)]
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    voice.channel = channel
    voice.disconnect = AsyncMock()
    bot._voice = voice

    async def _run() -> None:
        """Schedule twice; only the second task should complete Leave.
        RU: Планирует дважды; только вторая задача должна завершить Leave.
        """
        bot._schedule_empty_leave_check()
        first = bot._empty_leave_task
        bot._schedule_empty_leave_check()
        second = bot._empty_leave_task
        assert first is not second
        # Cancellation becomes visible after the event loop ticks.
        # RU: Отмена становится видимой после тика event loop.
        await asyncio.sleep(0)
        assert first.cancelled() or first.done()
        await second

    asyncio.run(_run())
    voice.disconnect.assert_awaited_once()


def test_manual_leave_cancels_pending_empty_check(bot_pair, monkeypatch):
    """UI Leave cancels a pending empty-channel check.
    RU: UI Leave отменяет pending проверку пустого канала.
    """
    monkeypatch.setattr("bot.EMPTY_CHANNEL_LEAVE_GRACE_SEC", 1.0)
    bot, _, _ = bot_pair
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    voice.channel = MagicMock(id=1, members=[])
    voice.disconnect = AsyncMock()
    bot._voice = voice

    async def _run() -> None:
        """Schedule check then Leave immediately — task must cancel.
        RU: Планирует check, затем сразу Leave — задача должна отмениться.
        """
        bot._schedule_empty_leave_check()
        pending = bot._empty_leave_task
        assert pending is not None
        await bot._leave()
        assert bot._empty_leave_task is None
        # Allow cancellation to settle.
        # RU: Даём отмене завершиться.
        await asyncio.sleep(0)
        assert pending.cancelled() or pending.done()

    asyncio.run(_run())
    voice.disconnect.assert_awaited_once()


def test_voice_state_update_schedules_empty_check(bot_pair, monkeypatch):
    """on_voice_state_update schedules a check when someone leaves our VC.
    RU: on_voice_state_update планирует check, когда кто-то уходит из нашего VC.
    """
    monkeypatch.setattr("bot.EMPTY_CHANNEL_LEAVE_GRACE_SEC", 0.01)
    bot, _, _ = bot_pair
    channel = MagicMock()
    channel.id = 99
    channel.members = []
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    voice.channel = channel
    voice.disconnect = AsyncMock()
    bot._voice = voice
    bot._guild_id = 1
    bot._channel_id = 99

    client = bot._ensure_client()
    # discord.py stores the listener as client._listeners or via event dispatch;
    # call the registered coroutine through the client event system.
    # RU: discord.py хранит listener; вызываем зарегистрированную корутину.
    before = MagicMock()
    before.channel = channel
    after = MagicMock()
    after.channel = None
    member = MagicMock()

    async def _run() -> None:
        """Dispatch voice_state_update and await the scheduled Leave.
        RU: Диспатчит voice_state_update и ждёт запланированный Leave.
        """
        await client.on_voice_state_update(member, before, after)
        assert bot._empty_leave_task is not None
        await bot._empty_leave_task

    asyncio.run(_run())
    voice.disconnect.assert_awaited_once()
    assert bot._voice is None
    # Mute-only update in same channel must not schedule.
    # RU: Апдейт только mute в том же канале не должен планировать.
    bot._voice = voice
    voice.is_connected.return_value = True
    before2 = MagicMock()
    before2.channel = channel
    after2 = MagicMock()
    after2.channel = channel

    async def _mute_only() -> None:
        """Same-channel mute/deaf update must be ignored.
        RU: Mute/deaf апдейт в том же канале должен игнорироваться.
        """
        await client.on_voice_state_update(member, before2, after2)
        assert bot._empty_leave_task is None

    asyncio.run(_mute_only())


def test_empty_channel_leave_grace_constant():
    """Grace period is a short positive debounce, not zero.
    RU: Grace — короткая положительная задержка, не ноль.
    """
    assert EMPTY_CHANNEL_LEAVE_GRACE_SEC > 0
    assert EMPTY_CHANNEL_LEAVE_GRACE_SEC <= 5.0


def test_status_exposes_self_deaf_default(bot_pair):
    """Status includes selfDeaf and defaults to True (SOU-28; not mute).
    RU: Status содержит selfDeaf и по умолчанию True (SOU-28; не mute).
    """
    bot, _, _ = bot_pair
    status = bot.status()
    assert status["selfDeaf"] is True
    assert bot._self_deaf is True


def test_set_self_deaf_without_loop_remembers(bot_pair):
    """Disabled/no-loop set_self_deaf still stores preference for later join.
    RU: set_self_deaf без loop всё равно сохраняет предпочтение для позднего join.
    """
    bot, _, _ = bot_pair
    status = bot.set_self_deaf(False)
    assert status["selfDeaf"] is False
    assert bot._self_deaf is False
    status = bot.set_self_deaf(True)
    assert status["selfDeaf"] is True


def test_apply_self_deaf_calls_change_voice_state_not_mute(bot_pair):
    """_apply_self_deaf uses change_voice_state(self_deaf=…) with self_mute=False.
    RU: _apply_self_deaf вызывает change_voice_state(self_deaf=…) при self_mute=False.
    """
    bot, _, _ = bot_pair
    bot._self_deaf = True
    guild = MagicMock()
    guild.change_voice_state = AsyncMock()
    channel = MagicMock()
    channel.guild = guild
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.channel = channel
    bot._voice = voice

    async def _run() -> None:
        """Apply deaf on connected voice.
        RU: Применяет deaf на подключённом voice.
        """
        await bot._apply_self_deaf()

    asyncio.run(_run())
    guild.change_voice_state.assert_awaited_once_with(
        channel=channel,
        self_mute=False,
        self_deaf=True,
    )

    bot._self_deaf = False

    async def _undeafen() -> None:
        """Apply undeafen (still never mute).
        RU: Снимает deaf (mute по-прежнему не ставим).
        """
        await bot._apply_self_deaf()

    asyncio.run(_undeafen())
    assert guild.change_voice_state.await_args.kwargs["self_deaf"] is False
    assert guild.change_voice_state.await_args.kwargs["self_mute"] is False


def test_set_self_deaf_applies_when_connected(bot_pair):
    """_set_self_deaf updates preference and pushes change_voice_state when in VC.
    RU: _set_self_deaf обновляет предпочтение и шлёт change_voice_state в VC.
    """
    bot, _, _ = bot_pair
    guild = MagicMock()
    guild.change_voice_state = AsyncMock()
    channel = MagicMock()
    channel.guild = guild
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.channel = channel
    bot._voice = voice

    async def _run() -> None:
        """Toggle deaf while connected.
        RU: Переключает deaf, будучи в канале.
        """
        status = await bot._set_self_deaf(False)
        assert status["selfDeaf"] is False

    asyncio.run(_run())
    assert bot._self_deaf is False
    guild.change_voice_state.assert_awaited_once_with(
        channel=channel,
        self_mute=False,
        self_deaf=False,
    )


def test_join_connects_with_self_deaf_not_mute(bot_pair, monkeypatch):
    """Fresh _join passes self_deaf preference and self_mute=False to connect.
    RU: Свежий _join передаёт предпочтение self_deaf и self_mute=False в connect.
    """
    import discord as discord_mod

    bot, _, _ = bot_pair
    monkeypatch.setenv("DISCORD_TOKEN", "unit-test-placeholder")
    bot.token = "unit-test-placeholder"
    bot._self_deaf = True

    guild = MagicMock()
    guild.id = 10
    channel = MagicMock(spec=discord_mod.VoiceChannel)
    channel.id = 20
    channel.guild = guild
    channel.connect = AsyncMock(return_value=MagicMock(
        is_connected=MagicMock(return_value=True),
        is_playing=MagicMock(return_value=False),
        is_paused=MagicMock(return_value=False),
        channel=channel,
    ))

    client = bot._ensure_client()
    client.get_channel = MagicMock(return_value=channel)

    async def _run() -> None:
        """Join a fresh channel and assert connect kwargs.
        RU: Join в новый канал и проверка kwargs connect.
        """
        await bot._join(10, 20)

    asyncio.run(_run())
    channel.connect.assert_awaited_once()
    kwargs = channel.connect.await_args.kwargs
    assert kwargs.get("self_deaf") is True
    assert kwargs.get("self_mute") is False


def test_join_move_to_reapplies_self_deaf(bot_pair, monkeypatch):
    """move_to path re-applies self-deaf (never mute) after switching channels.
    RU: Путь move_to снова ставит self-deaf (без mute) после смены канала.
    """
    import discord as discord_mod

    bot, _, _ = bot_pair
    monkeypatch.setenv("DISCORD_TOKEN", "unit-test-placeholder")
    bot.token = "unit-test-placeholder"
    bot._self_deaf = True

    guild = MagicMock()
    guild.id = 10
    guild.change_voice_state = AsyncMock()
    old_channel = MagicMock(spec=discord_mod.VoiceChannel)
    old_channel.id = 1
    old_channel.guild = guild
    new_channel = MagicMock(spec=discord_mod.VoiceChannel)
    new_channel.id = 2
    new_channel.guild = guild

    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    voice.channel = old_channel
    voice.move_to = AsyncMock()
    bot._voice = voice
    bot._guild_id = 10
    bot._channel_id = 1

    client = bot._ensure_client()
    client.get_channel = MagicMock(return_value=new_channel)

    async def _run() -> None:
        """Move to another channel in the same guild.
        RU: Переход в другой канал того же guild.
        """
        # After move_to, voice.channel should reflect the new channel for apply.
        # RU: После move_to voice.channel должен отражать новый канал для apply.
        async def _move(ch):
            voice.channel = ch

        voice.move_to.side_effect = _move
        await bot._join(10, 2)

    asyncio.run(_run())
    voice.move_to.assert_awaited_once_with(new_channel)
    guild.change_voice_state.assert_awaited_once_with(
        channel=new_channel,
        self_mute=False,
        self_deaf=True,
    )
