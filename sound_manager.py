"""Sound library skeleton: filesystem uploads + list/add (SQLite CRUD comes next)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

ALLOWED_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a"}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


class SoundManagerError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class SoundManager:
    def __init__(self, upload_dir: str | Path = "uploads") -> None:
        self.upload_dir = Path(upload_dir)
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    def list_tracks(self) -> list[dict[str, Any]]:
        tracks: list[dict[str, Any]] = []
        for path in sorted(self.upload_dir.iterdir()):
            if not path.is_file() or path.suffix.lower() not in ALLOWED_EXTENSIONS:
                continue
            tracks.append(
                {
                    "id": path.name,
                    "title": path.stem,
                    "filename": path.name,
                    "url": f"/media/{path.name}",
                    "path": str(path),
                }
            )
        return tracks

    def get_track(self, track_id: str) -> dict[str, Any] | None:
        for track in self.list_tracks():
            if track["id"] == track_id:
                return track
        return None

    def add_track(self, file_storage, nickname: str | None = None) -> dict[str, Any]:
        if file_storage is None or not getattr(file_storage, "filename", None):
            raise SoundManagerError("No file provided", 400)

        original_name = Path(file_storage.filename).name
        suffix = Path(original_name).suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise SoundManagerError(
                f"Unsupported format. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
                400,
            )

        track_id = f"{uuid.uuid4().hex}{suffix}"
        dest = self.upload_dir / track_id
        file_storage.save(dest)
        title = (nickname or Path(original_name).stem).strip() or Path(original_name).stem
        return {
            "id": track_id,
            "title": title,
            "filename": track_id,
            "url": f"/media/{track_id}",
            "path": str(dest),
            "originalName": original_name,
        }
