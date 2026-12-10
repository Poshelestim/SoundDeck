"""Discord voice bot: join/leave + FFmpeg playback of the shared queue."""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from typing import Any

import discord

from queue_service import QueueService
from sound_manager import SoundManager

logger = logging.getLogger("sounddeck.bot")


class DiscordBotService:
    """Runs discord.py on a dedicated asyncio loop (thread) and exposes sync helpers for Flask."""

    def __init__(self, queue: QueueService, sounds: SoundManager) -> None:
        self.queue = queue
        self.sounds = sounds
        self.token = (os.getenv("DISCORD_TOKEN") or "").strip()
        self.default_guild_id = _optional_int(os.getenv("DISCORD_GUILD_ID"))
        self.default_channel_id = _optional_int(os.getenv("DISCORD_VOICE_CHANNEL_ID"))

        intents = discord.Intents.default()
        intents.guilds = True
        intents.voice_states = True
        # No message_content / slash commands in v1 — UI drives control.
        self.client = discord.Client(intents=intents)

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._voice: discord.VoiceClient | None = None
        self._guild_id: int | None = None
        self._channel_id: int | None = None
        self._play_lock = asyncio.Lock()
        self._skip_requested = False
        self._stop_requested = False
        self._error: str | None = None

        self.queue.add_listener(self._on_queue_change)
        self._register_events()

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    def _register_events(self) -> None:
        @self.client.event
        async def on_ready() -> None:
            logger.info("Discord bot ready as %s", self.client.user)
            self._ready.set()

        @self.client.event
        async def on_disconnect() -> None:
            logger.warning("Discord gateway disconnected")

    def start(self) -> None:
        if not self.enabled:
            logger.warning("DISCORD_TOKEN not set — Discord bot disabled")
            return
        if self._thread and self._thread.is_alive():
            return

        def runner() -> None:
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            try:
                self._loop.run_until_complete(self.client.start(self.token))
            except Exception as exc:  # noqa: BLE001
                self._error = str(exc)
                logger.exception("Discord bot failed: %s", exc)
            finally:
                self._ready.clear()

        self._thread = threading.Thread(target=runner, name="discord-bot", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if not self._loop or not self.enabled:
            return

        async def _close() -> None:
            await self._leave()
            await self.client.close()

        fut = asyncio.run_coroutine_threadsafe(_close(), self._loop)
        try:
            fut.result(timeout=10)
        except Exception:  # noqa: BLE001
            logger.exception("Error while stopping Discord bot")

    def _run(self, coro, timeout: float = 30.0):
        if not self.enabled:
            raise RuntimeError("Discord bot disabled (missing DISCORD_TOKEN)")
        if not self._loop:
            raise RuntimeError("Discord bot is not running")
        if not self._ready.wait(timeout=15):
            raise RuntimeError(self._error or "Discord bot is not ready yet")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    def _on_queue_change(self) -> None:
        if not self.enabled or not self._loop or not self._ready.is_set():
            return
        if self._voice and self._voice.is_connected() and not self._voice.is_playing():
            asyncio.run_coroutine_threadsafe(self._pump_queue(), self._loop)

    def status(self) -> dict[str, Any]:
        connected = bool(self._voice and self._voice.is_connected())
        playing = bool(self._voice and self._voice.is_playing())
        paused = bool(self._voice and self._voice.is_paused())
        guild_name = None
        channel_name = None
        if connected and self._voice and self._voice.channel:
            channel_name = self._voice.channel.name
            if self._voice.channel.guild:
                guild_name = self._voice.channel.guild.name
        return {
            "enabled": self.enabled,
            "ready": self._ready.is_set(),
            "error": self._error,
            "connected": connected,
            "playing": playing,
            "paused": paused,
            "guildId": str(self._guild_id) if self._guild_id else None,
            "channelId": str(self._channel_id) if self._channel_id else None,
            "guildName": guild_name,
            "channelName": channel_name,
            "defaults": {
                "guildId": str(self.default_guild_id) if self.default_guild_id else None,
                "channelId": str(self.default_channel_id) if self.default_channel_id else None,
            },
            "botUser": str(self.client.user) if self.client.user else None,
        }

    def list_guilds(self) -> list[dict[str, Any]]:
        if not self.enabled or not self._ready.is_set():
            return []

        async def _list() -> list[dict[str, Any]]:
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
        guild_id = guild_id or self.default_guild_id
        channel_id = channel_id or self.default_channel_id
        if guild_id is None or channel_id is None:
            raise RuntimeError("guild_id and channel_id are required (or set DISCORD_* defaults)")
        return self._run(self._join(guild_id, channel_id))

    def leave(self) -> dict[str, Any]:
        if not self.enabled or not self._loop:
            return self.status()
        return self._run(self._leave())

    def skip(self) -> dict[str, Any]:
        return self._run(self._skip())

    def stop_playback(self) -> dict[str, Any]:
        return self._run(self._stop())

    async def _join(self, guild_id: int, channel_id: int) -> dict[str, Any]:
        channel = self.client.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self.client.fetch_channel(channel_id)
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
                await self._pump_queue()
                return self.status()
            await self._voice.move_to(channel)
        else:
            self._voice = await channel.connect()

        self._guild_id = guild_id
        self._channel_id = channel_id
        await self._pump_queue()
        return self.status()

    async def _leave(self) -> dict[str, Any]:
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

    async def _skip(self) -> dict[str, Any]:
        self._skip_requested = True
        if self._voice and (self._voice.is_playing() or self._voice.is_paused()):
            self._voice.stop()
        else:
            await self._pump_queue()
        return self.status()

    async def _stop(self) -> dict[str, Any]:
        self._stop_requested = True
        self.queue.clear(clear_now_playing=True)
        if self._voice and (self._voice.is_playing() or self._voice.is_paused()):
            self._voice.stop()
            # `_after_track` clears `_stop_requested` so it does not auto-advance.
        else:
            self._stop_requested = False
        self.queue.clear_now_playing()
        return self.status()

    async def _pump_queue(self) -> None:
        async with self._play_lock:
            if self._stop_requested:
                return
            if not self._voice or not self._voice.is_connected():
                return
            if self._voice.is_playing() or self._voice.is_paused():
                return

            item = self.queue.pop_next()
            if item is None:
                self.queue.clear_now_playing()
                return

            path = item.get("path")
            if not path or not os.path.exists(path):
                logger.error("Missing audio file for queue item: %s", item)
                # Continue with next item.
                self._loop.create_task(self._pump_queue())  # type: ignore[union-attr]
                return

            try:
                source = discord.FFmpegPCMAudio(path)
            except Exception as exc:  # noqa: BLE001
                logger.exception("FFmpeg source failed for %s: %s", path, exc)
                self._loop.create_task(self._pump_queue())  # type: ignore[union-attr]
                return

            def after_play(error: Exception | None) -> None:
                if error:
                    logger.error("Playback error: %s", error)
                if self._loop:
                    asyncio.run_coroutine_threadsafe(self._after_track(), self._loop)

            self._skip_requested = False
            self._voice.play(source, after=after_play)
            logger.info("Playing %s", item.get("title") or path)

    async def _after_track(self) -> None:
        self.queue.clear_now_playing()
        if self._stop_requested:
            self._stop_requested = False
            return
        # Whether skip or natural end — advance.
        self._skip_requested = False
        await self._pump_queue()


def _optional_int(value: str | None) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    return int(value)
