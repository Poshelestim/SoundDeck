"""Discord voice bot: join/leave + FFmpeg playback of the shared queue.
RU: Discord voice-бот: join/leave + воспроизведение общей очереди через FFmpeg.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import struct
import threading
import time
from typing import Any

import discord

from media_duration import probe_duration_seconds
from queue_autofill import autofill_pool_available, pick_autofill_track
from queue_service import QueueFullError, QueueService
from sound_manager import (
    DEFAULT_TRACK_VOLUME,
    MAX_TRACK_VOLUME,
    MIN_TRACK_VOLUME,
    SoundManager,
)

logger = logging.getLogger("sounddeck.bot")

# Brief grace so move_to / join settle before empty-channel Leave.
# RU: Короткая пауза, чтобы move_to/join успели завершиться до Leave из пустого канала.
EMPTY_CHANNEL_LEAVE_GRACE_SEC = 1.5

# SOU-18: Discord text chat commands (prefix `%`; any guild chat user; no slash).
# RU: SOU-18: текстовые команды Discord (префикс `%`; любой в чате; без slash).
CHAT_COMMAND_PREFIX = "%"
CHAT_COMMAND_NAMES: tuple[str, ...] = (
    "play",
    "skip",
    "stop",
    "tags",
    "random",
    "queue",
    "reconnect",
    "np",
    "clear",
    "arrive",
    "leave",
    "commands",
)


class DiscordBotService:
    """Runs discord.py on a dedicated asyncio loop (thread) and exposes sync helpers for Flask.
    RU: Запускает discord.py на отдельном asyncio-цикле (поток) и даёт sync-хелперы для Flask.

    Construction is side-effect free: no gateway thread, no event-loop binding.
    Call start() only from the real process entrypoint.
    RU: Конструктор без побочных эффектов: без gateway-потока и привязки event loop.
    Вызывайте start() только из реальной точки входа процесса.
    """

    def __init__(self, queue: QueueService, sounds: SoundManager) -> None:
        """Wire queue/sounds and read Discord env; do not start the gateway yet.
        RU: Связывает очередь/библиотеку и читает env Discord; gateway ещё не стартует.
        """
        self.queue = queue
        self.sounds = sounds
        self.token = (os.getenv("DISCORD_TOKEN") or "").strip()
        self.default_guild_id = _optional_int(os.getenv("DISCORD_GUILD_ID"))
        self.default_channel_id = _optional_int(os.getenv("DISCORD_VOICE_CHANNEL_ID"))

        self._intents = discord.Intents.default()
        self._intents.guilds = True
        self._intents.voice_states = True
        # Privileged: required to read `%…` message content in guild text channels (SOU-18).
        # Enable "Message Content Intent" for the bot in the Discord Developer Portal.
        # RU: Privileged: нужен, чтобы читать `%…` в текстовых каналах (SOU-18).
        # Включите Message Content Intent у бота в Discord Developer Portal.
        self._intents.message_content = True
        # Lazy: creating Client at import/init can bind an asyncio loop and break tests.
        # RU: Лениво: создание Client при import/init может привязать loop и сломать тесты.
        self.client: discord.Client | None = None

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._voice: discord.VoiceClient | None = None
        self._guild_id: int | None = None
        self._channel_id: int | None = None
        self._play_lock: asyncio.Lock | None = None
        self._play_lock_loop: asyncio.AbstractEventLoop | None = None
        self._skip_requested = False
        self._stop_requested = False
        # Hold auto-advance while delete waits for FFmpeg/after cleanup.
        # RU: Блокирует авто-продвижение, пока delete ждёт очистку FFmpeg/after.
        self._hold_advance = False
        # Remember a queue wake missed while Stop kept _pump_queue gated.
        # RU: Запоминает пробуждение очереди, пропущенное пока Stop блокировал _pump_queue.
        self._wake_after_stop = False
        # Coalesce scheduled pumps so empty-queue notify cannot spawn a Task storm.
        # RU: Схлопывает запланированные pump, чтобы notify пустой очереди не плодил Task-шторм.
        self._pump_scheduled = False
        # Debounced empty-channel Leave (cancel/replace on each voice update).
        # RU: Отложенный Leave из пустого канала (отмена/замена на каждом voice update).
        self._empty_leave_task: asyncio.Task | None = None
        self._playback_done: asyncio.Event | None = None
        self._error: str | None = None
        # Preferred Discord self-deaf (SOU-28): still plays; does not receive other voice.
        # Default on so soundboard bots skip inbound voice unless the UI turns it off.
        # Never paired with self-mute in this task.
        # RU: Предпочтительный Discord self-deaf (SOU-28): играет, чужой voice не принимает.
        # По умолчанию вкл — саундборд не слушает входящий voice, пока UI не выключит.
        # Self-mute в этой задаче не используется.
        self._self_deaf: bool = True

        self.queue.add_listener(self._on_queue_change)

    @property
    def enabled(self) -> bool:
        """True when DISCORD_TOKEN is present.
        RU: True, если задан DISCORD_TOKEN.
        """
        return bool(self.token)

    def _ensure_client(self) -> discord.Client:
        """Lazily construct the discord.Client and register events.
        RU: Лениво создаёт discord.Client и регистрирует события.
        """
        if self.client is None:
            self.client = discord.Client(intents=self._intents)
            self._register_events(self.client)
        return self.client

    def _register_events(self, client: discord.Client) -> None:
        """Attach on_ready / on_message / on_disconnect / voice_state handlers.
        RU: Вешает обработчики on_ready / on_message / on_disconnect / voice_state.
        """

        @client.event
        async def on_ready() -> None:
            """Mark the bot ready when the Discord gateway connects.
            RU: Помечает бота готовым при подключении к Discord gateway.
            """
            logger.info("Discord bot ready as %s", client.user)
            self._ready.set()

        @client.event
        async def on_disconnect() -> None:
            """Log Discord gateway disconnects.
            RU: Логирует отключения Discord gateway.
            """
            logger.warning("Discord gateway disconnected")

        @client.event
        async def on_message(message: discord.Message) -> None:
            """Dispatch SOU-18 `%` chat commands from any guild text-channel user.
            RU: Диспатчит SOU-18 `%`-команды от любого пользователя в текстовом канале гильдии.

            Ignores DMs, bots, and non-prefix messages. No role/allowlist.
            RU: Игнорирует ЛС, ботов и сообщения без префикса. Без ролей/allowlist.
            """
            await self._on_chat_message(message)

        @client.event
        async def on_voice_state_update(
            member: discord.Member,
            before: discord.VoiceState,
            after: discord.VoiceState,
        ) -> None:
            """Schedule empty-channel Leave when membership of our VC changes.
            RU: Планирует Leave из пустого канала при смене состава нашего VC.

            Bots do not count as occupants; mute/deaf-only updates are ignored.
            RU: Боты не считаются присутствующими; апдейты только mute/deaf игнорируются.
            """
            if not self._voice or not self._voice.is_connected():
                return
            our = self._voice.channel
            if our is None:
                return
            before_id = before.channel.id if before.channel else None
            after_id = after.channel.id if after.channel else None
            # Only react to joins/leaves that touch our current channel.
            # RU: Реагируем только на join/leave, затрагивающие наш текущий канал.
            if before_id != our.id and after_id != our.id:
                return
            # Ignore mute/deaf-only updates in the same channel.
            # RU: Игнорируем апдейты только mute/deaf в том же канале.
            if before_id == after_id == our.id:
                return
            logger.debug(
                "Voice state touch on our channel from %s — schedule empty check",
                member,
            )
            self._schedule_empty_leave_check()

    async def _on_chat_message(self, message: discord.Message) -> None:
        """Parse and run a `%` command from a guild text message (SOU-18).
        RU: Парсит и выполняет `%`-команду из текстового сообщения гильдии (SOU-18).
        """
        if message.guild is None:
            return
        author = message.author
        if getattr(author, "bot", False):
            return
        if self.client is not None and self.client.user is not None:
            if author.id == self.client.user.id:
                return
        command = parse_chat_command(message.content or "")
        if command is None:
            return
        try:
            reply = await self._dispatch_chat_command(command, message)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Chat command %%%s failed: %s", command, exc)
            reply = f"Error: {exc}"
        if not reply:
            return
        try:
            await message.channel.send(reply)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to send chat command reply: %s", exc)

    async def _dispatch_chat_command(
        self, command: str, message: discord.Message
    ) -> str:
        """Map a parsed command name to its handler reply text.
        RU: Сопоставляет имя команды с текстом ответа обработчика.
        """
        if command == "play":
            return await self._cmd_play()
        if command == "skip":
            return await self._cmd_skip()
        if command == "stop":
            return await self._cmd_stop()
        if command == "tags":
            return self._cmd_tags()
        if command == "random":
            return self._cmd_random()
        if command == "queue":
            return self._cmd_queue()
        if command == "reconnect":
            return await self._cmd_reconnect()
        if command == "np":
            return self._cmd_np()
        if command == "clear":
            return self._cmd_clear()
        if command == "arrive":
            return await self._cmd_arrive(message)
        if command == "leave":
            return await self._cmd_leave_guild(message)
        if command == "commands":
            return self._cmd_commands()
        return (
            f"Unknown command `%{command}`. "
            f"Try `%commands` for the list."
        )

    async def _cmd_play(self) -> str:
        """Enable autoplay (autoFillQueue) and wake idle playback for direct play.
        RU: Включает автовоспроизведение (autoFillQueue) и будит idle для прямого старта.
        """
        self.sounds.set_auto_fill_queue(True)
        primed = self.request_autofill()
        tags = self.sounds.get_auto_fill_tags()
        tag_note = f" (tags: {', '.join(tags)})" if tags else ""
        if primed:
            return (
                f"Autoplay enabled{tag_note}. "
                f"Next track starts in now-playing when idle."
            )
        return f"Autoplay enabled{tag_note}."

    async def _cmd_skip(self) -> str:
        """Skip current track (same as UI skip).
        RU: Пропуск текущего трека (как UI skip).
        """
        await self._skip()
        return "Skipped."

    async def _cmd_stop(self) -> str:
        """Stop playback and clear queue (same as UI stop).
        RU: Стоп воспроизведения и очистка очереди (как UI stop).
        """
        await self._stop()
        return "Stopped."

    def _cmd_tags(self) -> str:
        """List distinct library tags.
        RU: Список уникальных тегов библиотеки.
        """
        tags = self.sounds.list_all_tags()
        if not tags:
            return "No tags in the library."
        return "Tags: " + ", ".join(tags)

    def _cmd_random(self) -> str:
        """Enqueue one random track; respect autoFillTags when set.
        RU: Ставит один случайный трек; учитывает autoFillTags, если заданы.
        """
        tags = self.sounds.get_auto_fill_tags()
        tracks = self.sounds.list_tracks(tags=tags or None)
        if not tracks:
            if tags:
                return f"No tracks match autoFillTags ({', '.join(tags)})."
            return "Library is empty."
        track = random.choice(tracks)
        try:
            item = self.queue.enqueue(track)
        except QueueFullError as exc:
            return exc.message
        title = item.get("title") or track.get("nickname") or track["id"]
        filter_note = f" [tags: {', '.join(tags)}]" if tags else ""
        return f"Queued: {title}{filter_note}"

    def _cmd_queue(self) -> str:
        """List pending queue titles (not now-playing).
        RU: Список названий ожидающей очереди (без now-playing).
        """
        snap = self.queue.snapshot()
        pending = snap.get("queue") or []
        if not pending:
            return "Queue is empty."
        lines = [
            f"{idx}. {item.get('title') or item.get('trackId') or '?'}"
            for idx, item in enumerate(pending, start=1)
        ]
        max_size = snap.get("maxSize")
        header = f"Queue ({len(pending)}"
        if max_size is not None:
            header += f"/{max_size}"
        header += "):"
        return header + "\n" + "\n".join(lines)

    async def _cmd_reconnect(self) -> str:
        """Leave the current voice channel then rejoin the same one (keep queue).
        RU: Выходит из текущего VC и сразу входит снова (очередь сохраняется).
        """
        if not self._voice or not self._voice.is_connected():
            return "Not connected to a voice channel."
        channel = self._voice.channel
        guild_id = self._guild_id
        channel_id = self._channel_id
        if channel is not None:
            if guild_id is None and getattr(channel, "guild", None) is not None:
                guild_id = channel.guild.id
            if channel_id is None:
                channel_id = channel.id
        if guild_id is None or channel_id is None:
            return "Cannot reconnect: missing guild/channel."
        self._cancel_empty_leave_check()
        # Soft disconnect — do not wipe queue/now-playing (unlike UI Leave).
        # RU: Мягкий disconnect — без wipe очереди/now-playing (в отличие от UI Leave).
        if self._voice.is_playing() or self._voice.is_paused():
            self._voice.stop()
        await self._voice.disconnect()
        self._voice = None
        self._stop_requested = False
        await self._join(guild_id, channel_id)
        name = getattr(channel, "name", None) or str(channel_id)
        return f"Reconnected to {name}."

    def _cmd_np(self) -> str:
        """Now-playing title plus elapsed/total when known.
        RU: Сейчас играет: название и elapsed/total, если известны.
        """
        snap = self.queue.snapshot()
        now = snap.get("nowPlaying")
        if not now:
            return "Nothing playing."
        title = now.get("title") or now.get("trackId") or "?"
        elapsed = now.get("elapsedSec")
        duration = now.get("durationSec")
        if elapsed is not None or duration is not None:
            return (
                f"Now playing: {title} "
                f"({_format_mmss(elapsed)}/{_format_mmss(duration)})"
            )
        return f"Now playing: {title}"

    def _cmd_clear(self) -> str:
        """Clear pending queue without stopping now-playing (same as UI clear).
        RU: Очищает ожидающую очередь, не останавливая now-playing (как UI clear).
        """
        self.queue.clear(clear_now_playing=False)
        return "Queue cleared."

    async def _cmd_arrive(self, message: discord.Message) -> str:
        """Join the voice channel the calling member is currently in.
        RU: Входит в голосовой канал, где сейчас находится вызывающий.
        """
        author = message.author
        voice_state = getattr(author, "voice", None)
        channel = getattr(voice_state, "channel", None) if voice_state else None
        if channel is None and message.guild is not None:
            # Fallback: refresh member from guild cache (author may be bare User).
            # RU: Запасной путь: обновить member из кэша гильдии (author может быть User).
            member = message.guild.get_member(author.id)
            if member is not None:
                voice_state = getattr(member, "voice", None)
                channel = getattr(voice_state, "channel", None) if voice_state else None
        if channel is None:
            return "Join a voice channel first, then use `%arrive`."
        if not _is_voice_channel(channel):
            return "You are not in a joinable voice channel."
        await self._join(channel.guild.id, channel.id)
        return f"Joined {channel.name}."

    async def _cmd_leave_guild(self, message: discord.Message) -> str:
        """Leave the Discord guild/server (Nik: leave server, not only VC).
        RU: Покидает Discord-сервер (Nik: leave сервера, не только VC).
        """
        guild = message.guild
        if guild is None:
            return "Not in a server."
        name = guild.name
        # Disconnect + wipe playback if we are in this guild's VC first.
        # RU: Сначала disconnect + wipe playback, если мы в VC этой гильдии.
        if self._guild_id == guild.id:
            await self._leave()
        await guild.leave()
        return f"Left server {name}."

    def _cmd_commands(self) -> str:
        """List available `%` chat commands.
        RU: Список доступных `%`-команд чата.
        """
        return "Commands: " + ", ".join(f"`%{name}`" for name in CHAT_COMMAND_NAMES)

    def _ensure_play_lock(self) -> asyncio.Lock:
        """Create the play lock on the currently running loop (never at __init__).
        RU: Создаёт lock воспроизведения на текущем loop (никогда в __init__).
        """
        loop = asyncio.get_running_loop()
        if self._play_lock is None or self._play_lock_loop is not loop:
            self._play_lock = asyncio.Lock()
            self._play_lock_loop = loop
        return self._play_lock

    def _ensure_opus(self) -> None:
        """Load libopus so PCM voice is actually encoded (not silent).
        RU: Загружает libopus, чтобы PCM в voice реально кодировался (не тишина).
        """
        if discord.opus.is_loaded():
            return
        # Prefer discord.py's bundled Windows DLL; on Linux that .dll is present but
        # not loadable (invalid ELF), so always fall back to default / system paths.
        # RU: Сначала DLL из discord.py на Windows; на Linux этот .dll есть, но
        # не грузится (invalid ELF) — поэтому всегда падаем на system/default.
        target = "x64" if struct.calcsize("P") * 8 > 32 else "x86"
        bundled = os.path.join(os.path.dirname(discord.opus.__file__), "bin", f"libopus-0.{target}.dll")
        try:
            if os.name == "nt" and os.path.isfile(bundled):
                discord.opus.load_opus(bundled)
        except Exception as exc:  # noqa: BLE001
            logger.warning("bundled libopus load failed: %s", exc)

        if not discord.opus.is_loaded():
            try:
                if not discord.opus._load_default():  # noqa: SLF001
                    for path in (
                        "libopus.so.0",
                        "libopus.so",
                        "/usr/lib/x86_64-linux-gnu/libopus.so.0",
                        "/lib/x86_64-linux-gnu/libopus.so.0",
                    ):
                        try:
                            discord.opus.load_opus(path)
                        except Exception:  # noqa: BLE001
                            continue
                        if discord.opus.is_loaded():
                            break
            except Exception as exc:  # noqa: BLE001
                logger.exception("libopus load failed: %s", exc)

        if discord.opus.is_loaded():
            logger.info("libopus loaded for Discord voice")
        else:
            logger.error("libopus still not loaded — Discord playback will be silent")

    def start(self) -> None:
        """Start the Discord gateway thread when a token is configured.
        RU: Запускает поток Discord gateway, если токен задан.
        """
        if not self.enabled:
            logger.warning("DISCORD_TOKEN not set — Discord bot disabled")
            return
        if self._thread and self._thread.is_alive():
            return

        self._ensure_opus()
        client = self._ensure_client()

        def runner() -> None:
            """Run the discord.py client on a private event loop.
            RU: Запускает клиент discord.py на собственном event loop.
            """
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            try:
                self._loop.run_until_complete(client.start(self.token))
            except Exception as exc:  # noqa: BLE001
                self._error = str(exc)
                logger.exception("Discord bot failed: %s", exc)
            finally:
                self._ready.clear()

        self._thread = threading.Thread(target=runner, name="discord-bot", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Leave voice and close the Discord client from another thread.
        RU: Выходит из voice и закрывает Discord-клиент из другого потока.
        """
        if not self._loop or not self.enabled:
            return

        async def _close() -> None:
            """Async shutdown: leave VC then close the client.
            RU: Асинхронное завершение: leave VC, затем закрытие клиента.
            """
            await self._leave()
            if self.client is not None:
                await self.client.close()

        try:
            fut = asyncio.run_coroutine_threadsafe(_close(), self._loop)
            fut.result(timeout=10)
        except Exception:  # noqa: BLE001
            logger.exception("Error while stopping Discord bot")

    def _run(self, coro, timeout: float = 30.0):
        """Run a coroutine on the bot loop and wait for the result.
        RU: Выполняет корутину на loop бота и ждёт результат.
        """
        if not self.enabled:
            coro.close()
            raise RuntimeError("Discord bot disabled (missing DISCORD_TOKEN)")
        if not self._loop:
            coro.close()
            raise RuntimeError("Discord bot is not running")
        if not self._ready.wait(timeout=15):
            coro.close()
            raise RuntimeError(self._error or "Discord bot is not ready yet")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    def _schedule_pump(self) -> None:
        """Schedule _pump_queue without blocking the bot loop thread.
        RU: Планирует _pump_queue, не блокируя поток bot loop.

        Calling run_coroutine_threadsafe from the loop thread deadlocks heartbeats
        (notify during pop_next/clear_now_playing → re-entrant schedule).
        RU: Вызов run_coroutine_threadsafe из потока loop глушит heartbeat
        (notify из pop_next/clear_now_playing → реентерабельный schedule).

        Coalesce: at most one pending pump task (empty-queue notify used to spawn
        unbounded create_task loops and balloon RAM).
        RU: Схлопывание: не больше одного pending pump (notify пустой очереди раньше
        плодил бесконечные create_task и раздувал RAM).
        """
        if not self._loop:
            return
        if self._pump_scheduled:
            return
        self._pump_scheduled = True
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self._loop:
            self._loop.create_task(self._pump_queue())
        else:
            asyncio.run_coroutine_threadsafe(self._pump_queue(), self._loop)

    def _on_queue_change(self) -> None:
        """Kick playback when the queue changes and the bot is idle in VC.
        RU: Запускает воспроизведение при изменении очереди, если бот в VC и простаивает.

        While Stop/hold gates the pump, remember the wake so enqueue is not lost.
        Only when something is actually pending — Stop's own clear must not arm a wake,
        or a later nudge would restart playback right after Stop (SOU-45).
        RU: Пока Stop/hold блокирует pump, запоминаем wake, чтобы enqueue не потерялся.
        Только если pending реально есть — clear от самого Stop не должен ставить wake,
        иначе поздний nudge сразу после Stop снова запустит воспроизведение (SOU-45).

        Autoplay does **not** pre-fill pending while a track is still playing (SOU-69):
        the idle pump starts the next track straight into now-playing when current ends.
        RU: Автовоспроизведение **не** дозаполняет pending, пока трек ещё играет (SOU-69):
        idle pump ставит следующий трек сразу в now-playing, когда текущий закончится.
        """
        if not self.enabled or not self._loop or not self._ready.is_set():
            return
        if self._stop_requested:
            if self.queue.has_pending():
                self._wake_after_stop = True
            return
        if self._hold_advance:
            # Delete/release holds advance; remember wake for post-unlink nudge.
            # RU: Delete/release держит advance; запоминаем wake для nudge после unlink.
            if self.queue.has_pending():
                self._wake_after_stop = True
            return
        if self._voice and self._voice.is_connected() and not self._voice.is_playing():
            self._schedule_pump()

    def request_autofill(self) -> int:
        """Wake idle playback so autoplay can start the next track directly (SOU-69).
        RU: Будит idle playback, чтобы автовоспроизведение сразу стартовало трек (SOU-69).

        Does **not** enqueue into pending. Used when the operator enables autoplay via
        PATCH /api/settings or ``%play``. Returns 1 when a matching library track is
        available and pending is empty (playback can start on the next idle pump),
        else 0. Manual pending items are left untouched.
        RU: **Не** ставит в pending. Нужен при включении через PATCH /api/settings или
        ``%play``. Возвращает 1, если есть подходящий трек и pending пуст (playback
        стартует на следующем idle pump), иначе 0. Ручной pending не трогает.
        """
        ready = (
            self.sounds.get_auto_fill_queue()
            and not self.queue.has_pending()
            and autofill_pool_available(self.sounds)
        )
        self.nudge_playback()
        return 1 if ready else 0

    def status(self) -> dict[str, Any]:
        """Build a JSON-friendly Discord status snapshot for the UI/API.
        RU: Собирает JSON-снимок статуса Discord для UI/API.
        """
        connected = bool(self._voice and self._voice.is_connected())
        playing = bool(self._voice and self._voice.is_playing())
        paused = bool(self._voice and self._voice.is_paused())
        guild_name = None
        channel_name = None
        if connected and self._voice and self._voice.channel:
            channel_name = self._voice.channel.name
            if self._voice.channel.guild:
                guild_name = self._voice.channel.guild.name
        bot_user = None
        if self.client is not None and self.client.user is not None:
            bot_user = str(self.client.user)
        # Mirror queue progress so Discord status polls carry elapsed/total too.
        # RU: Зеркалим progress очереди, чтобы опрос Discord status тоже нёс elapsed/total.
        progress = self.queue.snapshot().get("progress")
        return {
            "enabled": self.enabled,
            "ready": self._ready.is_set(),
            "error": self._error,
            "connected": connected,
            "playing": playing,
            "paused": paused,
            # Preferred / last-applied self-deaf (not mute). Applied on join/toggle.
            # RU: Предпочтительный / последний self-deaf (не mute). Ставится на join/toggle.
            "selfDeaf": bool(self._self_deaf),
            "guildId": str(self._guild_id) if self._guild_id else None,
            "channelId": str(self._channel_id) if self._channel_id else None,
            "guildName": guild_name,
            "channelName": channel_name,
            "defaults": {
                "guildId": str(self.default_guild_id) if self.default_guild_id else None,
                "channelId": str(self.default_channel_id) if self.default_channel_id else None,
            },
            "botUser": bot_user,
            "progress": progress,
        }

    def list_guilds(self) -> list[dict[str, Any]]:
        """List guilds and their voice channels visible to the bot.
        RU: Список серверов и их голосовых каналов, видимых боту.
        """
        if not self.enabled or not self._ready.is_set() or self.client is None:
            return []

        async def _list() -> list[dict[str, Any]]:
            """Collect guild/channel metadata on the bot loop.
            RU: Собирает метаданные guild/channel на loop бота.
            """
            assert self.client is not None
            result = []
            for guild in self.client.guilds:
                channels = [
                    {"id": str(ch.id), "name": ch.name}
                    for ch in guild.voice_channels
                ]
                result.append(
                    {
                        "id": str(guild.id),
                        "name": guild.name,
                        "channels": channels,
                    }
                )
            return result

        return self._run(_list())

    def join(self, guild_id: int | None = None, channel_id: int | None = None) -> dict[str, Any]:
        """Join a voice channel (args or DISCORD_* defaults) and pump the queue.
        RU: Входит в голосовой канал (аргументы или DISCORD_* по умолчанию) и качает очередь.
        """
        guild_id = guild_id or self.default_guild_id
        channel_id = channel_id or self.default_channel_id
        if guild_id is None or channel_id is None:
            raise RuntimeError("guild_id and channel_id are required (or set DISCORD_* defaults)")
        return self._run(self._join(guild_id, channel_id))

    def leave(self) -> dict[str, Any]:
        """Leave voice and clear queue/playback state.
        RU: Выходит из voice и очищает очередь/состояние воспроизведения.
        """
        if not self.enabled or not self._loop:
            return self.status()
        return self._run(self._leave())

    def set_self_deaf(self, self_deaf: bool) -> dict[str, Any]:
        """Set Discord self-deaf only (never self-mute); apply now if connected.
        RU: Ставит только Discord self-deaf (без self-mute); сразу применяет, если в канале.

        Remembers the preference for the next join even when currently disconnected.
        RU: Запоминает предпочтение для следующего join, даже если сейчас не в канале.
        """
        if not self.enabled or not self._loop:
            # Bot disabled / no loop: still remember so a later start+join can apply it.
            # RU: Бот выкл / нет loop: всё равно запоминаем для позднего start+join.
            self._self_deaf = bool(self_deaf)
            return self.status()
        return self._run(self._set_self_deaf(bool(self_deaf)))

    def skip(self) -> dict[str, Any]:
        """Skip the current track (or advance if nothing is playing).
        RU: Пропускает текущий трек (или продвигает очередь, если ничего не играет).
        """
        return self._run(self._skip())

    def stop_playback(self) -> dict[str, Any]:
        """Stop playback and clear the queue.
        RU: Останавливает воспроизведение и очищает очередь.
        """
        return self._run(self._stop())

    def release_current_for_delete(self, track_id: str) -> dict[str, Any]:
        """Remove track from queue; stop voice only if still current; wait for after; no advance.
        RU: Убирает трек из очереди; stop voice только если ещё текущий; ждёт after; без продвижения.

        Used by DELETE so unlink runs only after the player releases the file, and so the
        same trackId cannot be pumped again before the file is gone. Stale deletes must not
        stop a already-advanced next track. When the deleted id is (or was) current, hold stays
        set until nudge_playback() so unlink cannot race a re-pump of the same file.
        RU: Для DELETE: unlink только после отпускания файла плеером; тот же trackId
        не попадёт в pump до удаления. Устаревший delete не должен стопать уже следующий трек.
        Если удаляемый id текущий — hold держится до nudge_playback(), чтобы unlink не
        гонялся с повторным pump того же файла.
        """
        if not self.enabled or not self._loop:
            self.queue.remove_track(track_id)
            return self.status()
        return self._run(self._release_current_for_delete(track_id))

    def nudge_playback(self) -> None:
        """Clear delete hold (if any) and schedule a queue pump when connected and idle.
        RU: Снимает delete-hold (если был) и планирует pump очереди при подключении и простое.
        """
        # Unlink window is over (or delete finished); always drop hold before gating checks.
        # RU: Окно unlink закончилось (или delete завершён); всегда снимаем hold до проверок gate.
        self._hold_advance = False
        if not self.enabled or not self._loop or not self._ready.is_set():
            return
        if self._stop_requested:
            # Nudge during stop gate: remember so a later clear can still start pending items.
            # RU: Nudge во время stop-gate: запоминаем, чтобы позже всё равно стартовали pending.
            self._wake_after_stop = True
            return
        if not self._voice or not self._voice.is_connected():
            return
        if self._voice.is_playing() or self._voice.is_paused():
            return
        self._wake_after_stop = False
        self._schedule_pump()

    @staticmethod
    def _count_humans_in_channel(channel: Any) -> int:
        """Count non-bot members currently in a voice channel.
        RU: Считает участников канала без ботов.

        Used by empty-channel Leave so other bots alone never keep us connected.
        RU: Для Leave из пустого канала: одни только боты не удерживают нас в VC.
        """
        if channel is None or not hasattr(channel, "members"):
            return 0
        # member.bot is True for Discord bots (including this client).
        # RU: member.bot == True у Discord-ботов (включая наш клиент).
        return sum(1 for m in channel.members if not getattr(m, "bot", False))

    def _cancel_empty_leave_check(self) -> None:
        """Cancel a pending empty-channel Leave task if one is scheduled.
        RU: Отменяет отложенный Leave из пустого канала, если он запланирован.

        Skips cancel when called from inside that same task (auto-Leave path),
        otherwise await self._leave() would cancel itself mid-flight.
        RU: Не отменяет, если вызвано изнутри той же задачи (путь auto-Leave),
        иначе await self._leave() отменил бы сам себя на полпути.
        """
        task = self._empty_leave_task
        self._empty_leave_task = None
        if task is None or task.done():
            return
        try:
            current = asyncio.current_task()
        except RuntimeError:
            current = None
        # Auto-Leave calls _leave while still inside this task — do not cancel self.
        # RU: Auto-Leave вызывает _leave, ещё находясь в этой задаче — себя не отменяем.
        if task is current:
            return
        task.cancel()

    def _schedule_empty_leave_check(self) -> None:
        """Debounce Leave: wait grace, then leave if no humans remain.
        RU: Debounce Leave: ждёт grace, затем выходит если людей не осталось.

        Replaces any prior pending check so rapid voice updates / move_to settle
        before we decide the channel is empty.
        RU: Заменяет предыдущую pending-проверку, чтобы быстрые voice update / move_to
        успели завершиться до решения, что канал пуст.

        Called from on_voice_state_update / _join on the bot loop.
        RU: Вызывается из on_voice_state_update / _join на bot loop.
        """
        # Cancel/replace so only the latest grace window can Leave.
        # RU: Отмена/замена — Leave может сделать только последнее grace-окно.
        self._cancel_empty_leave_check()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # No running loop (e.g. sync helper path) — nothing to schedule.
            # RU: Нет running loop (напр. sync-хелпер) — планировать некуда.
            return
        self._empty_leave_task = loop.create_task(self._leave_if_channel_empty())

    async def _leave_if_channel_empty(self) -> None:
        """After grace, Leave if our VC has zero non-bot humans.
        RU: После grace делает Leave, если в нашем VC нет людей (не ботов).

        Grace avoids false Leave during move_to / join membership churn.
        RU: Grace избегает ложного Leave при churn состава во время move_to / join.
        """
        try:
            await asyncio.sleep(EMPTY_CHANNEL_LEAVE_GRACE_SEC)
            if not self._voice or not self._voice.is_connected():
                return
            channel = self._voice.channel
            humans = self._count_humans_in_channel(channel)
            if humans > 0:
                logger.debug("Empty-channel check: %s human(s) still present — stay", humans)
                return
            logger.info(
                "Leaving voice channel %s — no non-bot humans remain",
                getattr(channel, "id", None),
            )
            # Same cleanup path as UI Leave (queue wipe + disconnect).
            # RU: Тот же путь очистки, что и UI Leave (wipe очереди + disconnect).
            await self._leave()
        except asyncio.CancelledError:
            # Newer schedule or manual Leave cancelled this check — stay put.
            # RU: Новая schedule или ручной Leave отменили эту проверку — остаёмся.
            return
        finally:
            # Drop handle if this is still the active scheduled task.
            # RU: Сбрасываем handle, если это всё ещё активная запланированная задача.
            current = asyncio.current_task()
            if self._empty_leave_task is current:
                self._empty_leave_task = None

    async def _join(self, guild_id: int, channel_id: int) -> dict[str, Any]:
        """Connect or move to the target voice channel, then pump the queue.
        RU: Подключается или переходит в целевой voice-канал, затем качает очередь.

        Also schedules an empty-channel Leave check (join into bots-only VC).
        RU: Также планирует проверку Leave из пустого канала (join в VC только с ботами).
        """
        client = self._ensure_client()
        channel = client.get_channel(channel_id)
        if channel is None:
            try:
                channel = await client.fetch_channel(channel_id)
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(f"Voice channel not found: {exc}") from exc
        if not isinstance(channel, discord.VoiceChannel):
            raise RuntimeError("Target is not a voice channel")
        if channel.guild.id != guild_id:
            raise RuntimeError("channel_id does not belong to guild_id")

        self._stop_requested = False
        if self._voice and self._voice.is_connected():
            if self._voice.channel and self._voice.channel.id == channel_id:
                self._guild_id = guild_id
                self._channel_id = channel_id
                # Re-apply preferred deaf on already-there re-join (never mute).
                # RU: Повторно ставим предпочтительный deaf при re-join already-there (без mute).
                await self._apply_self_deaf()
                await self._pump_queue()
                # Re-check emptiness after re-join / already-there path.
                # RU: Повторная проверка пустоты после re-join / уже-там пути.
                self._schedule_empty_leave_check()
                return self.status()
            await self._voice.move_to(channel)
            # move_to does not take self_deaf — re-apply after the move.
            # RU: move_to не принимает self_deaf — ставим снова после перехода.
            await self._apply_self_deaf()
        else:
            # Connect already deafened when preferred; self_mute stays False (SOU-28).
            # RU: Подключаемся уже deafened при предпочтении; self_mute всегда False (SOU-28).
            self._voice = await channel.connect(
                self_deaf=self._self_deaf,
                self_mute=False,
            )

        self._guild_id = guild_id
        self._channel_id = channel_id
        await self._pump_queue()
        # Join into an already-empty (humans=0) channel should Leave after grace.
        # RU: Join в уже пустой (humans=0) канал должен Leave после grace.
        self._schedule_empty_leave_check()
        return self.status()

    async def _apply_self_deaf(self) -> None:
        """Push preferred self-deaf via guild.change_voice_state; never self-mute.
        RU: Шлёт предпочтительный self-deaf через guild.change_voice_state; без self-mute.

        No-op when not connected. Keeps playback working while ignoring inbound voice.
        RU: No-op без подключения. Воспроизведение продолжается, входящий voice игнорируется.
        """
        if not self._voice or not self._voice.is_connected():
            return
        channel = self._voice.channel
        if channel is None or getattr(channel, "guild", None) is None:
            return
        # Explicit self_mute=False so toggling deaf cannot leave the bot muted.
        # RU: Явный self_mute=False, чтобы переключение deaf не оставляло бота в mute.
        await channel.guild.change_voice_state(
            channel=channel,
            self_mute=False,
            self_deaf=self._self_deaf,
        )

    async def _set_self_deaf(self, self_deaf: bool) -> dict[str, Any]:
        """Remember preference and apply it on the current voice connection if any.
        RU: Запоминает предпочтение и применяет на текущем voice-подключении, если есть.
        """
        self._self_deaf = self_deaf
        await self._apply_self_deaf()
        return self.status()

    async def _leave(self) -> dict[str, Any]:
        """Disconnect from voice and wipe queue + now-playing.
        RU: Отключается от voice и очищает очередь + now-playing.

        Cancels any pending empty-channel Leave check first.
        RU: Сначала отменяет любую pending-проверку Leave из пустого канала.
        """
        self._cancel_empty_leave_check()
        self._stop_requested = True
        self.queue.clear(clear_now_playing=True)
        if self._voice and self._voice.is_connected():
            if self._voice.is_playing() or self._voice.is_paused():
                self._voice.stop()
            await self._voice.disconnect()
        self._voice = None
        self._guild_id = None
        self._channel_id = None
        return self.status()

    def _arm_playback_done(self) -> asyncio.Event:
        """Create a fresh event signaled when after/_after_track finishes cleanup.
        RU: Создаёт новый event, сигнализируемый когда after/_after_track завершит очистку.
        """
        event = asyncio.Event()
        self._playback_done = event
        return event

    def _signal_playback_done(self) -> None:
        """Mark the current playback-done wait as finished.
        RU: Помечает текущее ожидание завершения playback как оконченное.
        """
        event = self._playback_done
        if event is not None and not event.is_set():
            event.set()

    async def _wait_playback_done(
        self, event: asyncio.Event, timeout: float = 10.0
    ) -> None:
        """Await FFmpeg/after cleanup (or timeout so deletes cannot hang forever).
        RU: Ждёт очистку FFmpeg/after (или таймаут, чтобы delete не завис навсегда).
        """
        try:
            await asyncio.wait_for(event.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            logger.warning("Timed out waiting for Discord playback cleanup")
        finally:
            if self._playback_done is event:
                self._playback_done = None

    async def _skip(self) -> dict[str, Any]:
        """Request skip: stop current audio or pump next if idle.
        RU: Запрос skip: останавливает текущее аудио или качает следующее, если простаивает.
        """
        self._skip_requested = True
        if self._voice and (self._voice.is_playing() or self._voice.is_paused()):
            self._voice.stop()
        else:
            await self._pump_queue()
        return self.status()

    async def _release_current_for_delete(self, track_id: str) -> dict[str, Any]:
        """Drop trackId from queue/nowPlaying; stop voice only if still current; wait for after.
        RU: Убирает trackId из очереди/nowPlaying; stop voice только если ещё текущий; ждёт after.

        Hold advance before any mutation so a concurrent after cannot promote the next item,
        then stop only when nowPlaying still matches trackId (stale delete must not kill the next track).
        If this id is current, leave hold set until nudge_playback() so unlink cannot race a re-pump.
        Stale deletes clear hold immediately so the already-advanced next track can finish normally.
        RU: Hold advance до мутаций, чтобы concurrent after не продвинул очередь; stop только если
        nowPlaying всё ещё этот trackId (устаревший delete не должен убивать следующий трек).
        Если id текущий — hold остаётся до nudge_playback(), чтобы unlink не гонялся с re-pump.
        Устаревший delete сразу снимает hold, чтобы уже продвинутый следующий трек мог завершиться.
        """
        # Gate first: block _after_track / _on_queue_change advance during the race window.
        # RU: Сначала gate: блокируем продвижение _after_track / _on_queue_change в окне гонки.
        self._hold_advance = True
        hold_for_unlink = False
        try:
            now = self.queue.snapshot().get("nowPlaying")
            is_current = bool(now and now.get("trackId") == track_id)
            playing = bool(
                self._voice
                and self._voice.is_connected()
                and (self._voice.is_playing() or self._voice.is_paused())
            )

            # Remove before stop so after cannot re-open the same file via double-pump.
            # RU: Удаляем до stop, чтобы after не открыл тот же файл через double-pump.
            self.queue.remove_track(track_id)

            if is_current and playing:
                done = self._arm_playback_done()
                self._voice.stop()
                await self._wait_playback_done(done)
            elif is_current:
                # Idle current (between pop and play / after not yet cleared): wait if after is in flight.
                # RU: Idle current (между pop и play / after ещё не очистил): ждём, если after в полёте.
                done = self._playback_done
                if done is not None and not done.is_set():
                    await self._wait_playback_done(done)

            # Keep hold through Flask unlink only when we actually released the current id.
            # RU: Держим hold через Flask unlink только если реально отпустили текущий id.
            hold_for_unlink = is_current
        finally:
            if not hold_for_unlink:
                self._hold_advance = False
            # Belt-and-suspenders if after never ran (mocks / odd clients).
            # RU: На всякий случай, если after не вызвали (моки / странные клиенты).
            now = self.queue.snapshot().get("nowPlaying")
            if now and now.get("trackId") == track_id:
                self.queue.clear_now_playing()
            self._signal_playback_done()
        return self.status()

    async def _stop(self) -> dict[str, Any]:
        """Stop audio, clear queue, and prevent auto-advance.
        RU: Останавливает аудио, очищает очередь и запрещает авто-продвижение.
        """
        self._stop_requested = True
        self._wake_after_stop = False
        self.queue.clear(clear_now_playing=True)
        if self._voice and (self._voice.is_playing() or self._voice.is_paused()):
            self._voice.stop()
            # `_after_track` clears `_stop_requested` and may wake a later enqueue.
            # RU: `_after_track` сбросит `_stop_requested` и может разбудить поздний enqueue.
        else:
            self._stop_requested = False
        self.queue.clear_now_playing()
        return self.status()

    async def _pump_queue(self) -> None:
        """If connected and idle, pop the next queue item and play via FFmpeg.
        RU: Если подключены и простаиваем — берём следующий элемент и играем через FFmpeg.
        """
        self._pump_scheduled = False
        async with self._ensure_play_lock():
            if self._stop_requested:
                # Enqueue during Stop: remember to pump once stop clears.
                # RU: Enqueue во время Stop: запомнить pump, когда stop снимется.
                self._wake_after_stop = True
                return
            if self._hold_advance:
                # Hold during delete/release: defer wake for post-unlink nudge.
                # RU: Hold во время delete/release: откладываем wake для nudge после unlink.
                self._wake_after_stop = True
                return
            if not self._voice or not self._voice.is_connected():
                return
            if self._voice.is_playing() or self._voice.is_paused():
                return

            # Autoplay (SOU-69): when pending is empty and we would idle, pick the next
            # library track and put it straight into now-playing (not pending).
            # Manual pending still wins via pop_next. Hold _pump_scheduled so
            # start_now's notify cannot spawn a sibling pump (double-play).
            # RU: Автовоспроизведение (SOU-69): если pending пуст и мы бы встали —
            # берём следующий трек библиотеки сразу в now-playing (не в pending).
            # Ручной pending по-прежнему через pop_next. Держим _pump_scheduled,
            # чтобы notify от start_now не породил соседний pump (double-play).
            if self.queue.has_pending():
                item = self.queue.pop_next()
            else:
                self._pump_scheduled = True
                try:
                    track = pick_autofill_track(self.sounds)
                    if track is not None:
                        item = self.queue.start_now(track)
                    else:
                        # Mirror empty pop_next: clear stale nowPlaying if needed.
                        # RU: Как пустой pop_next: сбрасываем устаревший nowPlaying.
                        self.queue.clear_now_playing()
                        item = None
                finally:
                    self._pump_scheduled = False

            if item is None:
                return

            # Re-check gates after pop: delete hold may have landed mid-pump on another task.
            # RU: Повторно проверяем gate после pop: delete-hold мог встать mid-pump на другой задаче.
            if self._hold_advance or self._stop_requested:
                self.queue.clear_now_playing()
                self._wake_after_stop = True
                return

            path = item.get("path")
            if not path or not os.path.exists(path):
                logger.error("Missing audio file for queue item: %s", item)
                self.queue.clear_now_playing()
                asyncio.get_running_loop().create_task(self._pump_queue())
                return

            try:
                # -nostdin: avoid Windows ffmpeg stdin stalls; -vn: audio-only PCM for Opus.
                # RU: -nostdin: без зависаний stdin на Windows; -vn: только audio PCM под Opus.
                ffmpeg_source = discord.FFmpegPCMAudio(
                    path,
                    before_options="-nostdin",
                    options="-vn",
                )
                # Apply saved per-track gain via PCMVolumeTransformer (0.0–2.0).
                # Prefer live library volume, fall back to queue snapshot.
                # RU: Применяем сохранённый gain трека через PCMVolumeTransformer (0.0–2.0).
                # Сначала живая громкость из библиотеки, иначе снимок из очереди.
                volume = self._resolve_play_volume(item)
                source = discord.PCMVolumeTransformer(ffmpeg_source, volume=volume)
            except Exception as exc:  # noqa: BLE001
                logger.exception("FFmpeg source failed for %s: %s", path, exc)
                self.queue.clear_now_playing()
                asyncio.get_running_loop().create_task(self._pump_queue())
                return

            if self._hold_advance or self._stop_requested:
                # File opened but delete/stop won the race — do not start playback.
                # RU: Файл открыт, но delete/stop выиграл гонку — не стартуем playback.
                self.queue.clear_now_playing()
                self._wake_after_stop = True
                return

            def after_play(error: Exception | None) -> None:
                """discord.py after-callback: schedule post-track advance on the bot loop.
                RU: after-колбэк discord.py: планирует продвижение очереди на loop бота.
                """
                if error:
                    logger.error("Playback error: %s", error)
                if self._loop:
                    asyncio.run_coroutine_threadsafe(self._after_track(), self._loop)

            self._skip_requested = False
            self._voice.play(source, after=after_play)
            # Stamp duration + start time for UI/API elapsed/total polling.
            # Probe is sync/fast (ffprobe metadata); failure leaves durationSec null.
            # RU: Ставим duration + старт для опроса elapsed/total в UI/API.
            # Зонд синхронный/быстрый (метаданные ffprobe); сбой → durationSec null.
            duration = probe_duration_seconds(path)
            self.queue.set_now_playing_timing(
                duration_sec=duration,
                started_at=time.time(),
            )
            logger.info(
                "Playing %s (volume=%.2f, duration=%s)",
                item.get("title") or path,
                volume,
                f"{duration:.1f}s" if duration is not None else "unknown",
            )

    def _resolve_play_volume(self, item: dict[str, Any]) -> float:
        """Resolve clamped playback volume for a queue item (library first).
        RU: Определяет ограниченную громкость воспроизведения для элемента очереди
        (сначала библиотека).

        Live library volume wins so a PATCH after enqueue still applies on play.
        Queue snapshot is the fallback when the track row is already gone.
        Gain is applied only at voice.play start (not mid-track).
        RU: Живая громкость из библиотеки важнее — PATCH после enqueue учтётся на play.
        Снимок очереди — запасной вариант, если строки трека уже нет.
        Gain применяется только при старте voice.play (не mid-track).
        """
        raw: Any = None
        track_id = item.get("trackId")
        if track_id:
            track = self.sounds.get_track(str(track_id))
            if track is not None:
                raw = track.get("volume")
        if raw is None:
            # Deleted library row / synthetic enqueue — use the queued snapshot.
            # RU: Удалённая строка библиотеки / синтетический enqueue — снимок из очереди.
            raw = item.get("volume", DEFAULT_TRACK_VOLUME)
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = DEFAULT_TRACK_VOLUME
        # NaN → unity gain rather than crashing PCMVolumeTransformer.
        # RU: NaN → единичный gain, чтобы не ронять PCMVolumeTransformer.
        if value != value:
            value = DEFAULT_TRACK_VOLUME
        return max(MIN_TRACK_VOLUME, min(MAX_TRACK_VOLUME, value))

    async def _after_track(self) -> None:
        """After a track ends or is skipped, optionally pump the next item.
        RU: После конца или skip трека при необходимости качает следующий элемент.
        """
        try:
            self.queue.clear_now_playing()
            if self._hold_advance:
                # Delete/release path waits here; caller unlinks then nudges playback.
                # RU: Путь delete/release ждёт здесь; вызывающий делает unlink и nudge.
                self._skip_requested = False
                if self._stop_requested:
                    # Stop completed under delete hold — clear sticky gate; defer pump until hold lifts.
                    # RU: Stop завершился под delete-hold — снимаем залипший gate; pump после снятия hold.
                    self._stop_requested = False
                    self._wake_after_stop = self._wake_after_stop or self.queue.has_pending()
                return
            if self._stop_requested:
                self._stop_requested = False
                # Stop→enqueue race: pump if a wake was recorded or items remain.
                # RU: Гонка Stop→enqueue: качаем, если был wake или остались элементы.
                wake = self._wake_after_stop or self.queue.has_pending()
                self._wake_after_stop = False
                if wake:
                    await self._pump_queue()
                return
            # Whether skip or natural end — advance.
            # RU: И при skip, и при естественном конце — продвигаем очередь.
            self._skip_requested = False
            await self._pump_queue()
        finally:
            self._signal_playback_done()


def _optional_int(value: str | None) -> int | None:
    """Parse an optional integer env value; blank/invalid become None (warn).
    RU: Парсит необязательное целое из env; пустое/некорректное → None (с предупреждением).
    """
    if value is None or str(value).strip() == "":
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        logger.warning(
            "Ignoring invalid Discord integer env value %r (treating as unset)",
            value,
        )
        return None


def _is_voice_channel(channel: Any) -> bool:
    """True when *channel* is a discord.VoiceChannel (test seam).
    RU: True, если *channel* — discord.VoiceChannel (шов для тестов).
    """
    return isinstance(channel, discord.VoiceChannel)


def parse_chat_command(content: str) -> str | None:
    """Return the `%` command name (casefold) or None if not a command line.
    RU: Возвращает имя `%`-команды (casefold) или None, если это не команда.

    Only the first token after the prefix is the command; extra args are ignored in v1.
    RU: Только первый токен после префикса — команда; лишние args в v1 игнорируются.
    """
    text = (content or "").strip()
    if not text.startswith(CHAT_COMMAND_PREFIX):
        return None
    body = text[len(CHAT_COMMAND_PREFIX) :].strip()
    if not body:
        return None
    name = body.split(None, 1)[0].casefold()
    # Strip accidental punctuation glued to the name (`%skip!` → skip!).
    # Keep alnum/_ only for the command token.
    # RU: Срезаем случайную пунктуацию (`%skip!` → skip!); только alnum/_.
    cleaned = "".join(ch for ch in name if ch.isalnum() or ch == "_")
    return cleaned or None


def _format_mmss(seconds: float | None) -> str:
    """Format seconds as m:ss; unknown values become `?`.
    RU: Форматирует секунды как m:ss; неизвестные значения → `?`.
    """
    if seconds is None:
        return "?"
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return "?"
    if value != value or value < 0:
        return "?"
    total = int(value)
    return f"{total // 60}:{total % 60:02d}"
