"""Docker / SOUNDDECK_* path bootstrap tests (SOU-46).
RU: Тесты bootstrap путей Docker / SOUNDDECK_* (SOU-46).
"""

from __future__ import annotations

from pathlib import Path


def test_create_app_honors_sounddeck_path_env(tmp_path, monkeypatch):
    """SOUNDDECK_UPLOAD_DIR / DB_PATH / BACKGROUNDS_DIR drive create_app defaults.
    RU: SOUNDDECK_UPLOAD_DIR / DB_PATH / BACKGROUNDS_DIR задают defaults create_app.
    """
    import app as app_module

    data = tmp_path / "vol"
    upload = data / "uploads"
    backgrounds = data / "backgrounds"
    db = data / "sounddeck.db"
    # Only the volume root exists — parents for uploads/db must be created.
    # RU: Есть только корень тома — parent для uploads/db должны создаться.
    data.mkdir()

    monkeypatch.setenv("SOUNDDECK_UPLOAD_DIR", str(upload))
    monkeypatch.setenv("SOUNDDECK_BACKGROUNDS_DIR", str(backgrounds))
    monkeypatch.setenv("SOUNDDECK_DB_PATH", str(db))

    flask_app = app_module.create_app(start_bot=False)
    assert flask_app is not None
    assert app_module.UPLOAD_DIR == upload
    assert app_module.BACKGROUNDS_DIR == backgrounds
    assert app_module.DB_PATH == db
    assert upload.is_dir()
    assert backgrounds.is_dir()
    assert db.is_file()

    client = flask_app.test_client()
    res = client.get("/api/tracks")
    assert res.status_code == 200
    assert res.get_json()["ok"] is True


def test_create_app_explicit_args_override_env(tmp_path, monkeypatch):
    """Explicit create_app paths win over SOUNDDECK_* env.
    RU: Явные пути create_app важнее SOUNDDECK_* env.
    """
    import app as app_module

    monkeypatch.setenv("SOUNDDECK_DB_PATH", str(tmp_path / "from-env.db"))
    explicit_db = tmp_path / "explicit" / "app.db"
    flask_app = app_module.create_app(
        upload_dir=tmp_path / "up",
        db_path=explicit_db,
        backgrounds_dir=tmp_path / "bg",
        start_bot=False,
    )
    assert flask_app is not None
    assert app_module.DB_PATH == explicit_db
    assert explicit_db.is_file()


def test_dockerfile_and_entrypoint_present():
    """Image ships entrypoint + mkdir for default data/ dirs (SOU-46/47).
    RU: Образ содержит entrypoint + mkdir для каталогов data/ по умолчанию (SOU-46/47).
    """
    root = Path(__file__).resolve().parents[1]
    entry = (root / "docker-entrypoint.sh").read_text(encoding="utf-8")
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    assert "mkdir -p" in entry
    assert "SOUNDDECK_DB_PATH" in entry
    assert "docker-entrypoint.sh" in dockerfile
    assert "ENTRYPOINT" in dockerfile
    assert "mkdir -p /app/data/uploads /app/data/backgrounds" in dockerfile
    assert "$APP_DIR/data/uploads" in entry


def test_compose_and_env_example_prefer_data_dir():
    """docker-compose.yml mounts a data dir and passes DISCORD_TOKEN placeholder.
    RU: docker-compose.yml монтирует data-каталог и передаёт плейсхолдер DISCORD_TOKEN.
    """
    root = Path(__file__).resolve().parents[1]
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    env_ex = (root / ".env.example").read_text(encoding="utf-8")
    assert "DISCORD_TOKEN: ${DISCORD_TOKEN" in compose
    assert "env_file:" in compose
    assert "SOUNDDECK_DB_PATH: /data/sounddeck.db" in compose
    assert "SOUNDDECK_UPLOAD_DIR: /data/uploads" in compose
    assert "SOUNDDECK_BACKGROUNDS_DIR: /data/backgrounds" in compose
    assert "./data" in compose or "SOUNDDECK_DATA_DIR" in compose
    assert "docker compose" in env_ex
    assert "DISCORD_TOKEN=" in env_ex
    assert "/data/sounddeck.db" in env_ex
