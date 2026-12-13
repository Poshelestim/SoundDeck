# syntax=docker/dockerfile:1
# SoundDeck — multi-stage image: uv + CPython 3.14 on alpine/musl, FFmpeg + opus at runtime.
# RU: Multi-stage образ: uv + CPython 3.14 на alpine/musl, FFmpeg + opus в runtime.
# Build: docker build -t sounddeck .
#
# Deploy convention: the container runs with an explicit user (compose `user:` /
# docker run --user) and data mounts with the right permissions; the image is
# uid-agnostic on purpose. The entrypoint fails early + clearly otherwise.
# RU: Деплой-конвенция: контейнер стартует под явным юзером (compose `user:` /
# docker run --user), data-монтирования с правильными правами; образ uid-агностичен.
# Иначе entrypoint падает рано и с внятной ошибкой.
#
# Prefer a directory volume (same layout as Compose):
#   mkdir -p data && docker run --rm -p 5000:5000 --env-file .env \
#     -e SOUNDDECK_UPLOAD_DIR=/data/uploads \
#     -e SOUNDDECK_BACKGROUNDS_DIR=/data/backgrounds \
#     -e SOUNDDECK_DB_PATH=/data/sounddeck.db \
#     -v "$PWD/data:/data" sounddeck
# Host file mounts: touch the db on the host first (missing file → Docker
# creates a directory and SQLite fails). Prefer a data directory volume.

FROM ghcr.io/astral-sh/uv:python3.14-alpine AS builder

WORKDIR /app

ENV UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Dependencies only, lockfile-driven; separate layer so source edits do not
# invalidate the dependency cache. Bytecode compilation intentionally skipped
# to keep the image small (startup cost is irrelevant for this app).
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

FROM python:3.14-alpine AS runtime

# FFmpeg for discord.FFmpegPCMAudio; libopus for Discord voice on musl;
# libsodium for PyNaCl; ca-certificates for the Discord gateway TLS.
RUN apk add --no-cache ffmpeg opus libsodium ca-certificates

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY . .

# Default data dirs in the image (volume mounts overlay these at runtime).
# Entrypoint also mkdir -p so empty named volumes get parents for the DB file.
RUN mkdir -p /app/data/uploads /app/data/backgrounds \
    && chmod +x /app/docker-entrypoint.sh

# Optional bake-in of the UI/API build string (SOU-68). Empty → runtime
# falls back to package version / git SHA / unknown via version_info.
# RU: Опциональная запечённая строка сборки для UI/API (SOU-68). Пусто →
# runtime берёт package / git SHA / unknown через version_info.
ARG SOUNDDECK_VERSION=
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FLASK_HOST=0.0.0.0 \
    FLASK_PORT=5000 \
    SOUNDDECK_UPLOAD_DIR=/app/data/uploads \
    SOUNDDECK_BACKGROUNDS_DIR=/app/data/backgrounds \
    SOUNDDECK_DB_PATH=/app/data/sounddeck.db \
    SOUNDDECK_VERSION=${SOUNDDECK_VERSION}

EXPOSE 5000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["python", "app.py"]