# Backgrounds / Фоны

Default path: `data/backgrounds/` (SOU-47; override with `SOUNDDECK_BACKGROUNDS_DIR`).

Путь по умолчанию: `data/backgrounds/` (SOU-47; переопределение — `SOUNDDECK_BACKGROUNDS_DIR`).

Drop `.jpg` / `.jpeg` / `.png` / `.webp` / `.gif` files here. SoundDeck rotates them as a full-bleed UI background.

Положите сюда файлы `.jpg` / `.jpeg` / `.png` / `.webp` / `.gif`. SoundDeck будет чередовать их как полноэкранный фон UI.

- Only those extensions are listed and served (other files are ignored).
- Пустая папка → прежний градиентный вид, без ошибок.
- Rotation interval: UI setting / `backgroundRotateSeconds` (default 45s, clamp 5–600).
- Интервал смены: настройка UI / `backgroundRotateSeconds` (по умолчанию 45 с, clamp 5–600).
- Reload the page after adding/removing images.
- Image bytes are gitignored; keep this README and `.gitkeep` in the repo.
- Migrating from the old repo-root `backgrounds/`: `python scripts/migrate_to_data_dir.py`
- Миграция со старого корневого `backgrounds/`: `python scripts/migrate_to_data_dir.py`
