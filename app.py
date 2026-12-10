"""SoundDeck local UI + JSON API. Flask thread + Discord asyncio bot in one process."""

from __future__ import annotations

import atexit
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_from_directory

from bot import DiscordBotService
from queue_service import QueueService
from sound_manager import SoundManager, SoundManagerError

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("sounddeck")

BASE_DIR = Path(__file__).resolve().parent

# Module-level handles rebound by create_app() / tests.
UPLOAD_DIR = BASE_DIR / "uploads"
DB_PATH = BASE_DIR / "sounddeck.db"
sounds: SoundManager
queue: QueueService
bot: DiscordBotService
app: Flask


def create_app(
    *,
    upload_dir: str | Path | None = None,
    db_path: str | Path | None = None,
    start_bot: bool = False,
) -> Flask:
    """Build (or rebuild) the Flask app and shared services.

    Tests pass temporary upload/db paths. Production uses defaults under BASE_DIR.
    """
    global UPLOAD_DIR, DB_PATH, sounds, queue, bot, app

    UPLOAD_DIR = Path(upload_dir) if upload_dir is not None else BASE_DIR / "uploads"
    DB_PATH = Path(db_path) if db_path is not None else BASE_DIR / "sounddeck.db"
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    flask_app = Flask(__name__)
    flask_app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

    sounds = SoundManager(upload_dir=UPLOAD_DIR, db_path=DB_PATH)
    queue = QueueService()
    bot = DiscordBotService(queue=queue, sounds=sounds)

    _register_routes(flask_app)

    if start_bot:
        bot.start()

    app = flask_app
    return flask_app


def _error(message: str, status: int = 400):
    return jsonify({"ok": False, "error": message}), status


def _parse_tags(raw) -> list[str]:
    """Accept comma-separated string or JSON list of tag strings."""
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(t).strip() for t in raw if str(t).strip()]
    if isinstance(raw, str):
        return [t.strip() for t in raw.split(",") if t.strip()]
    raise SoundManagerError("tags must be a list or comma-separated string", 400)


def _register_routes(flask_app: Flask) -> None:
    @flask_app.errorhandler(SoundManagerError)
    def handle_sound_error(exc: SoundManagerError):
        return _error(exc.message, exc.status_code)

    @flask_app.get("/")
    def index():
        return render_template("index.html")

    @flask_app.get("/api/tracks")
    def api_list_tracks():
        return jsonify({"ok": True, "tracks": sounds.list_tracks()})

    @flask_app.post("/api/tracks")
    def api_add_track():
        file = request.files.get("file")
        nickname = request.form.get("nickname")
        tags = _parse_tags(request.form.get("tags", ""))
        track = sounds.add_track(file, nickname=nickname, tags=tags)
        return jsonify({"ok": True, "track": track}), 201

    @flask_app.patch("/api/tracks/<track_id>")
    def api_update_track(track_id: str):
        data = request.get_json(silent=True) or {}
        if "nickname" not in data and "tags" not in data:
            return _error("nickname or tags is required")
        track = None
        if "nickname" in data:
            track = sounds.rename_track(track_id, data.get("nickname"))
        if "tags" in data:
            track = sounds.update_tags(track_id, _parse_tags(data.get("tags")))
        return jsonify({"ok": True, "track": track})

    @flask_app.delete("/api/tracks/<track_id>")
    def api_delete_track(track_id: str):
        track = sounds.delete_track(track_id)
        queue.remove_track(track_id)
        # If deleted track was playing, skip to next.
        status = bot.status()
        if status.get("playing") and status.get("connected"):
            try:
                bot.skip()
            except Exception:  # noqa: BLE001
                logger.exception("Skip after delete failed")
        return jsonify({"ok": True, "track": track})

    @flask_app.get("/media/<path:filename>")
    def media(filename: str):
        return send_from_directory(UPLOAD_DIR, filename)

    @flask_app.get("/api/queue")
    def api_queue():
        return jsonify({"ok": True, **queue.snapshot()})

    @flask_app.post("/api/queue")
    def api_enqueue():
        data = request.get_json(silent=True) or {}
        track_id = data.get("trackId") or data.get("track_id")
        if not track_id:
            return _error("trackId is required")
        track = sounds.get_track(track_id)
        if track is None:
            return _error("Track not found", 404)
        item = queue.enqueue(track)
        # Queue listener kicks Discord playback when the bot is already in a VC.
        return jsonify({"ok": True, "item": item, **queue.snapshot()}), 201

    @flask_app.delete("/api/queue/<item_id>")
    def api_dequeue(item_id: str):
        if not queue.remove(item_id):
            return _error("Queue item not found", 404)
        return jsonify({"ok": True, **queue.snapshot()})

    @flask_app.post("/api/queue/clear")
    def api_queue_clear():
        queue.clear(clear_now_playing=False)
        return jsonify({"ok": True, **queue.snapshot()})

    @flask_app.post("/api/queue/skip")
    def api_queue_skip():
        try:
            status = bot.skip()
        except Exception as exc:  # noqa: BLE001
            return _error(str(exc), 400)
        return jsonify({"ok": True, "discord": status, **queue.snapshot()})

    @flask_app.post("/api/queue/stop")
    def api_queue_stop():
        try:
            status = bot.stop_playback()
        except Exception as exc:  # noqa: BLE001
            return _error(str(exc), 400)
        return jsonify({"ok": True, "discord": status, **queue.snapshot()})

    @flask_app.get("/api/discord/status")
    def api_discord_status():
        return jsonify({"ok": True, "discord": bot.status(), **queue.snapshot()})

    @flask_app.get("/api/discord/guilds")
    def api_discord_guilds():
        try:
            guilds = bot.list_guilds() if bot.enabled else []
        except Exception as exc:  # noqa: BLE001
            return _error(str(exc), 400)
        return jsonify({"ok": True, "guilds": guilds, "discord": bot.status()})

    @flask_app.post("/api/discord/join")
    def api_discord_join():
        data = request.get_json(silent=True) or {}
        guild_id = data.get("guildId") or data.get("guild_id")
        channel_id = data.get("channelId") or data.get("channel_id")
        try:
            status = bot.join(
                int(guild_id) if guild_id not in (None, "") else None,
                int(channel_id) if channel_id not in (None, "") else None,
            )
        except Exception as exc:  # noqa: BLE001
            return _error(str(exc), 400)
        return jsonify({"ok": True, "discord": status, **queue.snapshot()})

    @flask_app.post("/api/discord/leave")
    def api_discord_leave():
        try:
            status = bot.leave()
        except Exception as exc:  # noqa: BLE001
            return _error(str(exc), 400)
        return jsonify({"ok": True, "discord": status, **queue.snapshot()})

    @flask_app.post("/api/discord/skip")
    def api_discord_skip():
        return api_queue_skip()

    @flask_app.post("/api/discord/stop")
    def api_discord_stop():
        return api_queue_stop()


def _startup() -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    bot.start()


# Default app instance for `flask run` / imports; bot starts only via __main__.
create_app(start_bot=False)
atexit.register(lambda: bot.stop() if bot else None)


if __name__ == "__main__":
    _startup()
    # Localhost-only for v1 (no auth).
    host = os.getenv("FLASK_HOST", "127.0.0.1")
    port = int(os.getenv("FLASK_PORT", "5000"))
    # use_reloader=False so the Discord thread is not double-started.
    app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)
