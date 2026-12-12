"""Default data/ layout + migration script tests (SOU-47).
RU: Тесты defaults под data/ и скрипта миграции (SOU-47).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _load_migrate_module():
    """Load scripts/migrate_to_data_dir.py without requiring a package.
    RU: Загружает scripts/migrate_to_data_dir.py без пакета.
    """
    path = ROOT / "scripts" / "migrate_to_data_dir.py"
    spec = importlib.util.spec_from_file_location("migrate_to_data_dir", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_create_app_defaults_under_data_dir(tmp_path, monkeypatch):
    """Without SOUNDDECK_*, create_app uses BASE_DIR/data/{uploads,backgrounds,db}.
    RU: Без SOUNDDECK_* create_app использует BASE_DIR/data/{uploads,backgrounds,db}.
    """
    import app as app_module

    monkeypatch.delenv("SOUNDDECK_UPLOAD_DIR", raising=False)
    monkeypatch.delenv("SOUNDDECK_BACKGROUNDS_DIR", raising=False)
    monkeypatch.delenv("SOUNDDECK_DB_PATH", raising=False)
    monkeypatch.setattr(app_module, "BASE_DIR", tmp_path)
    monkeypatch.setattr(app_module, "DATA_DIR", tmp_path / "data")

    flask_app = app_module.create_app(start_bot=False)
    assert flask_app is not None
    assert app_module.UPLOAD_DIR == tmp_path / "data" / "uploads"
    assert app_module.BACKGROUNDS_DIR == tmp_path / "data" / "backgrounds"
    assert app_module.DB_PATH == tmp_path / "data" / "sounddeck.db"
    assert app_module.UPLOAD_DIR.is_dir()
    assert app_module.BACKGROUNDS_DIR.is_dir()
    assert app_module.DB_PATH.is_file()


def test_sounddeck_env_still_overrides_data_defaults(tmp_path, monkeypatch):
    """SOUNDDECK_* env overrides remain above data/ defaults (SOU-46/47).
    RU: SOUNDDECK_* env по-прежнему выше defaults data/ (SOU-46/47).
    """
    import app as app_module

    monkeypatch.setattr(app_module, "BASE_DIR", tmp_path)
    monkeypatch.setattr(app_module, "DATA_DIR", tmp_path / "data")
    custom = tmp_path / "custom"
    monkeypatch.setenv("SOUNDDECK_UPLOAD_DIR", str(custom / "up"))
    monkeypatch.setenv("SOUNDDECK_BACKGROUNDS_DIR", str(custom / "bg"))
    monkeypatch.setenv("SOUNDDECK_DB_PATH", str(custom / "db.sqlite"))

    app_module.create_app(start_bot=False)
    assert app_module.UPLOAD_DIR == custom / "up"
    assert app_module.BACKGROUNDS_DIR == custom / "bg"
    assert app_module.DB_PATH == custom / "db.sqlite"


def test_dockerfile_defaults_use_app_data():
    """Image mkdir + ENV default to /app/data/… (Compose still uses /data).
    RU: mkdir + ENV образа → /app/data/… (Compose по-прежнему /data).
    """
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    entry = (ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "mkdir -p /app/data/uploads /app/data/backgrounds" in dockerfile
    assert "SOUNDDECK_DB_PATH=/app/data/sounddeck.db" in dockerfile
    assert "$APP_DIR/data/uploads" in entry
    assert "$APP_DIR/data/sounddeck.db" in entry


def test_migrate_moves_legacy_root_into_data(tmp_path, monkeypatch):
    """Migration script moves root uploads/backgrounds/db into data/.
    RU: Скрипт миграции переносит корневые uploads/backgrounds/db в data/.
    """
    migrate = _load_migrate_module()
    monkeypatch.setattr(migrate, "ROOT", tmp_path)
    monkeypatch.setattr(migrate, "DATA", tmp_path / "data")
    monkeypatch.setattr(migrate, "LEGACY_UPLOADS", tmp_path / "uploads")
    monkeypatch.setattr(migrate, "LEGACY_BACKGROUNDS", tmp_path / "backgrounds")
    monkeypatch.setattr(migrate, "LEGACY_DB", tmp_path / "sounddeck.db")
    monkeypatch.setattr(migrate, "DEST_UPLOADS", tmp_path / "data" / "uploads")
    monkeypatch.setattr(migrate, "DEST_BACKGROUNDS", tmp_path / "data" / "backgrounds")
    monkeypatch.setattr(migrate, "DEST_DB", tmp_path / "data" / "sounddeck.db")

    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / ".gitkeep").write_text("", encoding="utf-8")
    (tmp_path / "uploads" / "a.wav").write_bytes(b"RIFF")
    (tmp_path / "backgrounds").mkdir()
    (tmp_path / "backgrounds" / "README.md").write_text("# old", encoding="utf-8")
    (tmp_path / "backgrounds" / "hero.jpg").write_bytes(b"\xff\xd8")
    (tmp_path / "sounddeck.db").write_bytes(b"sqlite")
    (tmp_path / "sounddeck.db-wal").write_bytes(b"wal")

    dry = migrate.migrate(dry_run=True)
    assert any("dry-run" in line for line in dry)
    assert (tmp_path / "uploads" / "a.wav").is_file()

    applied = migrate.migrate(dry_run=False)
    assert any(line.startswith("MOVED") for line in applied)
    assert (tmp_path / "data" / "uploads" / "a.wav").is_file()
    assert (tmp_path / "data" / "backgrounds" / "hero.jpg").is_file()
    assert (tmp_path / "data" / "sounddeck.db").is_file()
    assert (tmp_path / "data" / "sounddeck.db-wal").is_file()
    assert not (tmp_path / "uploads" / "a.wav").exists()
    assert not (tmp_path / "backgrounds" / "hero.jpg").exists()
    # Placeholder README at legacy root is left alone.
    # RU: Плейсхолдер README в старом корне не трогаем.
    assert (tmp_path / "backgrounds" / "README.md").is_file()

    # Second run is a no-op when destinations already exist / sources gone.
    # RU: Повторный запуск — no-op, если назначения уже есть / источники ушли.
    again = migrate.migrate(dry_run=False)
    assert any("nothing to migrate" in line or line.startswith("SKIP") for line in again)
