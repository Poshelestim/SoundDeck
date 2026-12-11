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


def test_invalid_discord_env_ids_are_ignored(tmp_library, monkeypatch):
    """Bug 2: non-numeric DISCORD_* IDs must not crash DiscordBotService.__init__.
    RU: Баг 2: нечисловые DISCORD_* ID не должны ронять DiscordBotService.__init__.
    """
    monkeypatch.setenv("DISCORD_TOKEN", "unit-test-placeholder")
    monkeypatch.setenv("DISCORD_GUILD_ID", "abc")
    monkeypatch.setenv("DISCORD_VOICE_CHANNEL_ID", "not-a-number")
    upload_dir, db_path = tmp_library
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
    # Hold stays until Flask unlink + nudge_playback clears it.
    # RU: Hold держится, пока Flask unlink + nudge_playback его не снимут.
    assert bot._hold_advance is True
    bot.nudge_playback()
    assert bot._hold_advance is False
    ffmpeg.assert_not_called()
    voice.play.assert_not_called()
    snap = queue.snapshot()
    assert snap["nowPlaying"] is None
    assert snap["queue"] == []  # duplicate same-id copies removed before wait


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
    ffmpeg.assert_called_once_with(str(audio))
    voice.play.assert_called_once()
    assert voice.play.call_args.args[0] is fake_source
    assert queue.snapshot()["nowPlaying"]["trackId"] == "next"


def test_on_queue_change_records_wake_while_stopped(bot_pair):
    """_on_queue_change during Stop sets _wake_after_stop instead of pumping.
    RU: _on_queue_change во время Stop ставит _wake_after_stop вместо pump.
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

    with patch("bot.asyncio.run_coroutine_threadsafe") as schedule:
        bot._on_queue_change()
    assert bot._wake_after_stop is True
    schedule.assert_not_called()
    assert queue.snapshot()["queue"] == []


def test_on_queue_change_records_wake_while_hold_advance(bot_pair):
    """_on_queue_change during delete hold records deferred wake instead of pumping.
    RU: _on_queue_change во время hold delete запоминает deferred wake вместо pump.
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
    assert bot._wake_after_stop is True
    schedule.assert_not_called()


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
    """Stop during delete hold must not leave _stop_requested sticky after after runs.
    RU: Stop во время delete-hold не должен оставлять _stop_requested залипшим после after.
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
