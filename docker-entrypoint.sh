#!/bin/sh
# SoundDeck container entrypoint (SOU-46/47): ensure data dirs exist before app.py.
# RU: Entrypoint контейнера SoundDeck (SOU-46/47): каталоги данных до запуска app.py.
set -eu

APP_DIR="${APP_DIR:-/app}"
# Defaults match local data/ layout; Compose overrides to /data via SOUNDDECK_*.
# RU: Defaults как локальный data/; Compose перекрывает на /data через SOUNDDECK_*.
UPLOAD_DIR="${SOUNDDECK_UPLOAD_DIR:-$APP_DIR/data/uploads}"
BACKGROUNDS_DIR="${SOUNDDECK_BACKGROUNDS_DIR:-$APP_DIR/data/backgrounds}"
DB_PATH="${SOUNDDECK_DB_PATH:-$APP_DIR/data/sounddeck.db}"

mkdir -p "$UPLOAD_DIR" "$BACKGROUNDS_DIR"
DB_PARENT=$(dirname "$DB_PATH")
mkdir -p "$DB_PARENT"

# Docker bind-mounts a missing host *file* as an empty *directory*.
# RU: Docker монтирует отсутствующий host-*файл* как пустой *каталог*.
if [ -d "$DB_PATH" ]; then
  echo "sounddeck: ERROR: SQLite path is a directory: $DB_PATH" >&2
  echo "sounddeck: Docker creates a directory when the host file is missing." >&2
  echo "sounddeck: Fix: 'touch' the host db file before -v, or mount a data dir" >&2
  echo "sounddeck: (see README Docker section). Do not bind-mount a missing file." >&2
  exit 1
fi

exec "$@"
