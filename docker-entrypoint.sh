#!/bin/sh
# SoundDeck container entrypoint: ensure data dirs exist and are writable before app.py.
# RU: Entrypoint контейнера SoundDeck: каталоги данных существуют и writeable до запуска app.py.
set -eu

APP_DIR="${APP_DIR:-/app}"
# Defaults match local data/ layout; Compose overrides to /data via SOUNDDECK_*.
# RU: Defaults как локальный data/; Compose перекрывает на /data через SOUNDDECK_*.
UPLOAD_DIR="${SOUNDDECK_UPLOAD_DIR:-$APP_DIR/data/uploads}"
BACKGROUNDS_DIR="${SOUNDDECK_BACKGROUNDS_DIR:-$APP_DIR/data/backgrounds}"
DB_PATH="${SOUNDDECK_DB_PATH:-$APP_DIR/data/sounddeck.db}"
DB_PARENT=$(dirname "$DB_PATH")

# Deploy runs the container with an explicit user (--user / compose user:) and
# mounts data dirs with the right permissions; fail early + clearly otherwise.
# RU: Деплой стартует контейнер под явным юзером и монтирует data с правильными
# правами; иначе падаем рано и с внятной ошибкой, а не позже в SQLite/FFmpeg.
if ! mkdir -p "$UPLOAD_DIR" "$BACKGROUNDS_DIR" "$DB_PARENT"; then
  echo "sounddeck: ERROR: cannot create data directories (upload=$UPLOAD_DIR backgrounds=$BACKGROUNDS_DIR db_parent=$DB_PARENT)" >&2
  echo "sounddeck: Fix: run with --user matching the mount owner (compose: user:), or chown the mount." >&2
  exit 1
fi

for dir in "$UPLOAD_DIR" "$BACKGROUNDS_DIR" "$DB_PARENT"; do
  if [ ! -w "$dir" ]; then
    echo "sounddeck: ERROR: directory is not writable by uid $(id -u): $dir" >&2
    echo "sounddeck: Fix: run with --user matching the mount owner (compose: user:), or chown the mount." >&2
    exit 1
  fi
done

# Docker bind-mounts a missing host *file* as an empty *directory*.
# RU: Docker монтирует отсутствующий host-*file* как пустой *directory*.
if [ -d "$DB_PATH" ]; then
  echo "sounddeck: ERROR: SQLite path is a directory: $DB_PATH" >&2
  echo "sounddeck: Docker creates a directory when the host file is missing." >&2
  echo "sounddeck: Fix: 'touch' the host db file before -v, or mount a data dir" >&2
  echo "sounddeck: (see README Docker section). Do not bind-mount a missing file." >&2
  exit 1
fi

# SQLite also needs the db file itself to be writable when it exists.
if [ -f "$DB_PATH" ] && [ ! -w "$DB_PATH" ]; then
  echo "sounddeck: ERROR: database file is not writable by uid $(id -u): $DB_PATH" >&2
  echo "sounddeck: Fix: run with --user matching the mount owner (compose: user:), or chown the mount." >&2
  exit 1
fi

exec "$@"