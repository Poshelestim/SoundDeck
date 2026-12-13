"""SOU-18 Discord `%` chat commands — offline unit tests (no live Discord).
RU: SOU-18 Discord `%`-команды — офлайн юнит-тесты (без живого Discord).
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot import (
    CHAT_COMMAND_NAMES,
    CHAT_COMMAND_PREFIX,
    DiscordBotService,
    _format_mmss,
    parse_chat_command,
)
from queue_service import QueueService
from sound_manager import SoundManager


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


def test_parse_chat_command():
    """Prefix parser accepts `%name`, casefolds, ignores args; rejects non-commands.
    RU: Парсер префикса принимает `%name`, casefold, игнор args; отвергает не-команды.
    """
    assert parse_chat_command("%play") == "play"
    assert parse_chat_command("  %SKIP  ") == "skip"
    assert parse_chat_command("%Random extra") == "random"
    assert parse_chat_command("%np") == "np"
    assert parse_chat_command("%commands") == "commands"
    assert parse_chat_command("play") is None
    assert parse_chat_command("!") is None
    assert parse_chat_command("%") is None
    assert parse_chat_command("") is None
    assert parse_chat_command("%skip!") == "skip"


def test_format_mmss():
    """Elapsed/duration formatter uses m:ss and `?` for unknowns.
    RU: Форматтер elapsed/duration — m:ss и `?` для неизвестных.
    """
    assert _format_mmss(0) == "0:00"
    assert _format_mmss(75) == "1:15"
    assert _format_mmss(None) == "?"
    assert _format_mmss(float("nan")) == "?"


def test_message_content_intent_enabled(bot_pair):
    """SOU-18 requires message_content intent on the client intents object.
    RU: SOU-18 требует message_content intent на объекте intents клиента.
    """
    bot, _, _ = bot_pair
    assert bot._intents.message_content is True


def test_cmd_commands_lists_all(bot_pair):
    """`%commands` lists every locked command name with the `%` prefix.
    RU: `%commands` перечисляет все зафиксированные имена с префиксом `%`.
    """
    bot, _, _ = bot_pair
    text = bot._cmd_commands()
    assert text.startswith("Commands:")
    for name in CHAT_COMMAND_NAMES:
        assert f"`%{name}`" in text
    assert CHAT_COMMAND_PREFIX == "%"


def test_cmd_play_enables_autofill(bot_pair, wav_file_storage):
    """`%play` turns on autoFillQueue and primes direct play without pending (SOU-69).
    RU: `%play` включает autoFillQueue и готовит прямой старт без pending (SOU-69).
    """
    bot, queue, sounds = bot_pair
    sounds.add_track(wav_file_storage("a.wav"), nickname="A")
    assert sounds.get_auto_fill_queue() is False

    async def _run() -> str:
        """Enable autoplay on a temporary loop.
        RU: Включает автовоспроизведение на временном loop.
        """
        bot._loop = asyncio.get_running_loop()
        bot._ready.set()
        bot.token = "unit-test-placeholder"
        return await bot._cmd_play()

    reply = asyncio.run(_run())
    assert sounds.get_auto_fill_queue() is True
    assert "Autoplay enabled" in reply
    assert "now-playing" in reply
    assert "Enqueued" not in reply
    assert queue.pending_count() == 0


def test_cmd_tags_and_random_respect_autofill_tags(bot_pair, wav_file_storage):
    """`%tags` lists tags; `%random` filters by autoFillTags when set.
    RU: `%tags` перечисляет теги; `%random` фильтрует по autoFillTags, если заданы.
    """
    bot, queue, sounds = bot_pair
    sounds.add_track(wav_file_storage("1.wav"), nickname="SfxOne", tags=["sfx"])
    sounds.add_track(wav_file_storage("2.wav"), nickname="MemeTwo", tags=["meme"])
    assert bot._cmd_tags() == "Tags: meme, sfx"

    sounds.set_auto_fill_tags(["sfx"])
    with patch("bot.random.choice", side_effect=lambda pool: pool[0]):
        reply = bot._cmd_random()
    assert "Queued: SfxOne" in reply
    assert "sfx" in reply
    assert queue.pending_count() == 1
    assert queue.snapshot()["queue"][0]["trackId"] == sounds.list_tracks(tags=["sfx"])[0]["id"]


def test_cmd_queue_and_clear(bot_pair):
    """`%queue` lists pending titles; `%clear` drops pending only.
    RU: `%queue` перечисляет pending; `%clear` сбрасывает только pending.
    """
    bot, queue, _ = bot_pair
    assert bot._cmd_queue() == "Queue is empty."
    queue.set_now_playing({"trackId": "np1", "title": "Playing"})
    queue.enqueue(
        {
            "id": "t1",
            "nickname": "First",
            "filename": "a.wav",
            "path": "/tmp/a.wav",
            "url": "/media/a.wav",
        }
    )
    queue.enqueue(
        {
            "id": "t2",
            "nickname": "Second",
            "filename": "b.wav",
            "path": "/tmp/b.wav",
            "url": "/media/b.wav",
        }
    )
    listed = bot._cmd_queue()
    assert "1. First" in listed
    assert "2. Second" in listed
    assert bot._cmd_clear() == "Queue cleared."
    assert queue.pending_count() == 0
    assert queue.snapshot()["nowPlaying"]["trackId"] == "np1"


def test_cmd_np(bot_pair):
    """`%np` reports title and timing when present.
    RU: `%np` сообщает название и тайминг, если есть.
    """
    bot, queue, _ = bot_pair
    assert bot._cmd_np() == "Nothing playing."
    queue.set_now_playing({"trackId": "t1", "title": "Hello"})
    queue.set_now_playing_timing(duration_sec=90.0, started_at=1_700_000_000.0)
    with patch("queue_service.time.time", return_value=1_700_000_010.0):
        text = bot._cmd_np()
    assert "Now playing: Hello" in text
    assert "0:10/1:30" in text


def test_cmd_skip_and_stop(bot_pair):
    """`%skip` / `%stop` call the same async paths as the UI.
    RU: `%skip` / `%stop` вызывают те же async-пути, что и UI.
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
    voice.is_playing.return_value = True
    voice.is_paused.return_value = False
    bot._voice = voice

    async def _run() -> tuple[str, str]:
        """Run skip then stop under a temporary loop.
        RU: Запускает skip, затем stop на временном loop.
        """
        skip_reply = await bot._cmd_skip()
        stop_reply = await bot._cmd_stop()
        return skip_reply, stop_reply

    skip_reply, stop_reply = asyncio.run(_run())
    assert skip_reply == "Skipped."
    assert stop_reply == "Stopped."
    assert bot._skip_requested is True
    assert voice.stop.call_count >= 1
    assert queue.pending_count() == 0
    assert queue.snapshot()["nowPlaying"] is None


def test_cmd_arrive_joins_caller_channel(bot_pair):
    """`%arrive` joins the caller's current voice channel.
    RU: `%arrive` входит в текущий голосовой канал вызывающего.
    """
    bot, _, _ = bot_pair
    guild = MagicMock()
    guild.id = 10
    channel = MagicMock()
    channel.id = 20
    channel.name = "General"
    channel.guild = guild

    member = MagicMock()
    member.id = 99
    member.bot = False
    member.voice = MagicMock()
    member.voice.channel = channel

    message = MagicMock()
    message.guild = guild
    message.author = member

    async def _run() -> str:
        """Arrive while treating caller's channel as a VoiceChannel.
        RU: Arrive, считая канал вызывающего VoiceChannel.
        """
        with patch("bot._is_voice_channel", return_value=True):
            with patch.object(bot, "_join", new_callable=AsyncMock) as join:
                join.return_value = {}
                reply = await bot._cmd_arrive(message)
                join.assert_awaited_once_with(10, 20)
                return reply

    reply = asyncio.run(_run())
    assert reply == "Joined General."


def test_cmd_arrive_requires_voice(bot_pair):
    """`%arrive` without a caller VC returns a helpful error.
    RU: `%arrive` без VC у вызывающего возвращает понятную ошибку.
    """
    bot, _, _ = bot_pair
    guild = MagicMock()
    guild.get_member.return_value = None
    member = MagicMock()
    member.id = 1
    member.voice = None
    message = MagicMock()
    message.guild = guild
    message.author = member

    reply = asyncio.run(bot._cmd_arrive(message))
    assert "Join a voice channel" in reply


def test_cmd_reconnect_preserves_queue(bot_pair):
    """`%reconnect` soft-disconnects and rejoins without clearing the queue.
    RU: `%reconnect` мягко отключается и входит снова без очистки очереди.
    """
    bot, queue, _ = bot_pair
    queue.enqueue(
        {
            "id": "keep",
            "nickname": "Keep",
            "filename": "keep.wav",
            "path": "/tmp/keep.wav",
            "url": "/media/keep.wav",
        }
    )
    channel = MagicMock()
    channel.id = 42
    channel.name = "Lobby"
    channel.guild = MagicMock(id=7)
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    voice.channel = channel
    voice.disconnect = AsyncMock()
    bot._voice = voice
    bot._guild_id = 7
    bot._channel_id = 42

    async def _run() -> str:
        """Reconnect with mocked _join.
        RU: Reconnect с замоканным _join.
        """
        with patch.object(bot, "_join", new_callable=AsyncMock) as join:
            join.return_value = {}
            reply = await bot._cmd_reconnect()
            join.assert_awaited_once_with(7, 42)
            return reply

    reply = asyncio.run(_run())
    assert "Reconnected" in reply
    voice.disconnect.assert_awaited_once()
    assert queue.pending_count() == 1
    assert queue.snapshot()["queue"][0]["trackId"] == "keep"


def test_cmd_leave_guild(bot_pair):
    """`%leave` leaves the guild after clearing VC when connected there.
    RU: `%leave` покидает гильдию после очистки VC, если бот там подключён.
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
    guild = MagicMock()
    guild.id = 55
    guild.name = "NikServer"
    guild.leave = AsyncMock()
    voice = MagicMock()
    voice.is_connected.return_value = True
    voice.is_playing.return_value = False
    voice.is_paused.return_value = False
    voice.disconnect = AsyncMock()
    bot._voice = voice
    bot._guild_id = 55
    bot._channel_id = 1
    message = MagicMock()
    message.guild = guild

    reply = asyncio.run(bot._cmd_leave_guild(message))
    assert reply == "Left server NikServer."
    guild.leave.assert_awaited_once()
    voice.disconnect.assert_awaited_once()
    assert queue.pending_count() == 0
    assert bot._voice is None


def test_on_chat_message_ignores_bots_and_dms(bot_pair):
    """Handler ignores DMs, bot authors, and non-prefix content.
    RU: Обработчик игнорирует ЛС, авторов-ботов и сообщения без префикса.
    """
    bot, _, _ = bot_pair
    send = AsyncMock()

    async def _dm() -> None:
        """DM message must be ignored.
        RU: ЛС должно игнорироваться.
        """
        msg = MagicMock()
        msg.guild = None
        msg.author = MagicMock(bot=False, id=1)
        msg.content = "%commands"
        msg.channel = MagicMock(send=send)
        await bot._on_chat_message(msg)

    async def _bot_author() -> None:
        """Bot author must be ignored.
        RU: Автор-бот должен игнорироваться.
        """
        msg = MagicMock()
        msg.guild = MagicMock()
        msg.author = MagicMock(bot=True, id=2)
        msg.content = "%commands"
        msg.channel = MagicMock(send=send)
        await bot._on_chat_message(msg)

    async def _plain() -> None:
        """Non-prefix text must be ignored.
        RU: Текст без префикса должен игнорироваться.
        """
        msg = MagicMock()
        msg.guild = MagicMock()
        msg.author = MagicMock(bot=False, id=3)
        msg.content = "hello"
        msg.channel = MagicMock(send=send)
        await bot._on_chat_message(msg)

    asyncio.run(_dm())
    asyncio.run(_bot_author())
    asyncio.run(_plain())
    send.assert_not_awaited()


def test_on_chat_message_dispatches_commands(bot_pair):
    """Guild `%commands` message gets a reply listing commands.
    RU: Сообщение `%commands` в гильдии получает ответ со списком команд.
    """
    bot, _, _ = bot_pair
    send = AsyncMock()
    msg = MagicMock()
    msg.guild = MagicMock()
    msg.author = MagicMock(bot=False, id=9)
    msg.content = "%commands"
    msg.channel = MagicMock(send=send)

    asyncio.run(bot._on_chat_message(msg))
    send.assert_awaited_once()
    body = send.await_args.args[0]
    assert "`%play`" in body
    assert "`%leave`" in body


def test_unknown_command_hint(bot_pair):
    """Unknown `%foo` replies with a hint to `%commands`.
    RU: Неизвестная `%foo` отвечает подсказкой про `%commands`.
    """
    bot, _, _ = bot_pair
    msg = MagicMock()
    reply = asyncio.run(bot._dispatch_chat_command("foo", msg))
    assert "Unknown command" in reply
    assert "%commands" in reply
