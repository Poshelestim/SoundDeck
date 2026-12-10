"""Shared pytest fixtures — hermetic temp DB/uploads, no Discord token."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from werkzeug.datastructures import FileStorage

from tests.helpers import make_wav_bytes


@pytest.fixture(autouse=True)
def _clear_discord_env(monkeypatch):
    for key in (
        "DISCORD_TOKEN",
        "DISCORD_GUILD_ID",
        "DISCORD_VOICE_CHANNEL_ID",
    ):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def _mock_discord_client(monkeypatch):
    """Never construct a real discord.Client during tests."""
    fake = MagicMock(name="DiscordClient")
    fake.user = None
    fake.guilds = []

    def _factory(*_args, **_kwargs):
        return fake

    monkeypatch.setattr("discord.Client", _factory)
    monkeypatch.setattr("bot.discord.Client", _factory)
    return fake


@pytest.fixture
def tmp_library(tmp_path: Path):
    upload_dir = tmp_path / "uploads"
    db_path = tmp_path / "sounddeck.db"
    upload_dir.mkdir()
    return upload_dir, db_path


@pytest.fixture
def sound_manager(tmp_library):
    from sound_manager import SoundManager

    upload_dir, db_path = tmp_library
    return SoundManager(upload_dir=upload_dir, db_path=db_path)


@pytest.fixture
def queue_service():
    from queue_service import QueueService

    return QueueService()


@pytest.fixture
def wav_bytes():
    return make_wav_bytes()


@pytest.fixture
def wav_file_storage(wav_bytes):
    def _factory(filename: str = "tone.wav") -> FileStorage:
        return FileStorage(
            stream=io.BytesIO(wav_bytes),
            filename=filename,
            content_type="audio/wav",
        )

    return _factory


@pytest.fixture
def sample_track(sound_manager, wav_file_storage):
    return sound_manager.add_track(
        wav_file_storage("hello.wav"),
        nickname="Hello",
        tags=["demo", "test"],
    )


@pytest.fixture
def flask_client(tmp_library):
    """Flask test client bound to temp upload/db; Discord bot not started."""
    import app as app_module

    upload_dir, db_path = tmp_library
    flask_app = app_module.create_app(
        upload_dir=upload_dir,
        db_path=db_path,
        start_bot=False,
    )
    flask_app.config["TESTING"] = True
    return flask_app.test_client()
