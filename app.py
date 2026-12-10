"""SoundDeck Flask baseline — local UI + library list/upload."""

from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_from_directory

from sound_manager import SoundManager, SoundManagerError

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

sounds = SoundManager(upload_dir=UPLOAD_DIR)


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
    track = sounds.add_track(file, nickname=nickname)
    return jsonify({"ok": True, "track": track}), 201


@app.get("/media/<path:filename>")
def media(filename: str):
    return send_from_directory(UPLOAD_DIR, filename)


if __name__ == "__main__":
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False, threaded=True)
