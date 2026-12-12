# SoundDeck — multi-stage image with astral uv + FFmpeg (Python 3.12).
# Build: docker build -t sounddeck .
# Prefer directory volume (SOU-47 local + Compose align):
#   mkdir -p data && docker run --rm -p 5000:5000 --env-file .env \
#     -e SOUNDDECK_UPLOAD_DIR=/data/uploads \
#     -e SOUNDDECK_BACKGROUNDS_DIR=/data/backgrounds \
#     -e SOUNDDECK_DB_PATH=/data/sounddeck.db \
#     -v "$PWD/data:/data" sounddeck
# Or mount onto image defaults: -v "$PWD/data:/app/data"
# Host file mounts: touch the db on the host first (missing file → Docker
# creates a directory and SQLite fails). Prefer a data directory volume.

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

COPY requirements.txt ./
RUN uv venv /app/.venv \
    && uv pip install --python /app/.venv/bin/python -r requirements.txt

FROM python:3.12-slim-bookworm AS runtime

# FFmpeg for discord.FFmpegPCMAudio; libopus for Discord voice on Linux.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libopus0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY . .

# Default data dirs in the image (volume mounts overlay these at runtime).
# Entrypoint also mkdir -p so empty named volumes get parents for the DB file.
# RU: Каталоги данных в образе (volume перекрывает их в runtime).
# Entrypoint тоже mkdir -p, чтобы пустые named volumes получили parent для БД.
RUN mkdir -p /app/data/uploads /app/data/backgrounds \
    && chmod +x /app/docker-entrypoint.sh

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FLASK_HOST=0.0.0.0 \
    FLASK_PORT=5000 \
    SOUNDDECK_UPLOAD_DIR=/app/data/uploads \
    SOUNDDECK_BACKGROUNDS_DIR=/app/data/backgrounds \
    SOUNDDECK_DB_PATH=/app/data/sounddeck.db

EXPOSE 5000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["python", "app.py"]
