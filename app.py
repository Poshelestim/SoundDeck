"""SoundDeck Flask app — library CRUD + in-memory play queue."""

from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_from_directory

from queue_service import QueueService
from sound_manager import SoundManager, SoundManagerError

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
DB_PATH = BASE_DIR / "sounddeck.db"

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

sounds = SoundManager(upload_dir=UPLOAD_DIR, db_path=DB_PATH)
queue = QueueService()


def _error(message: str, status: int = 400):
    return jsonify({"ok": False, "error": message}), status


@app.errorhandler(SoundManagerError)
def handle_sound_error(exc: SoundManagerError):
    return _error(exc.message, exc.status_code)


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/tracks")
def api_list_tracks():
    return jsonify({"ok": True, "tracks": sounds.list_tracks()})


@app.post("/api/tracks")
def api_add_track():
    file = request.files.get("file")
    nickname = request.form.get("nickname")
    tags_raw = request.form.get("tags", "").strip()
    tags = [t.strip() for t in tags_raw.split(",") if t.strip()] if tags_raw else []
    track = sounds.add_track(file, nickname=nickname, tags=tags)
    return jsonify({"ok": True, "track": track}), 201


@app.patch("/api/tracks/<track_id>")
def api_rename_track(track_id: str):
    data = request.get_json(silent=True) or {}
    nickname = data.get("nickname")
    if nickname is None:
        return _error("nickname is required")
    track = sounds.rename_track(track_id, nickname)
    return jsonify({"ok": True, "track": track})


@app.delete("/api/tracks/<track_id>")
def api_delete_track(track_id: str):
    track = sounds.delete_track(track_id)
    queue.remove_track(track_id)
    return jsonify({"ok": True, "track": track})


@app.get("/media/<path:filename>")
def media(filename: str):
    return send_from_directory(UPLOAD_DIR, filename)


@app.get("/api/queue")
def api_queue():
    return jsonify({"ok": True, **queue.snapshot()})


@app.post("/api/queue")
def api_enqueue():
    data = request.get_json(silent=True) or {}
    track_id = data.get("trackId") or data.get("track_id")
    if not track_id:
        return _error("trackId is required")
    track = sounds.get_track(track_id)
    if track is None:
        return _error("Track not found", 404)
    item = queue.enqueue(track)
    return jsonify({"ok": True, "item": item, **queue.snapshot()}), 201


@app.delete("/api/queue/<item_id>")
def api_dequeue(item_id: str):
    if not queue.remove(item_id):
        return _error("Queue item not found", 404)
    return jsonify({"ok": True, **queue.snapshot()})


@app.post("/api/queue/clear")
def api_queue_clear():
    queue.clear(clear_now_playing=False)
    return jsonify({"ok": True, **queue.snapshot()})


if __name__ == "__main__":
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False, threaded=True)
