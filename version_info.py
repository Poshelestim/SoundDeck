"""Resolve the SoundDeck build/version string for UI and API.
RU: Резолвит строку сборки/версии SoundDeck для UI и API.

Precedence / Приоритет:
  1. ``SOUNDDECK_VERSION`` env (non-empty) — Docker/GHCR or operator override
  2. Package version from ``importlib.metadata`` / ``pyproject.toml``
  3. Short git SHA (``git rev-parse --short HEAD``)
  4. ``unknown``
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger("sounddeck.version")

ENV_VERSION = "SOUNDDECK_VERSION"
UNKNOWN_VERSION = "unknown"
PACKAGE_NAME = "sounddeck"
_BASE_DIR = Path(__file__).resolve().parent
# Semver-ish token from pyproject (quoted or bare).
# RU: Semver-подобный токен из pyproject (в кавычках или без).
_PYPROJECT_VERSION_RE = re.compile(
    r'(?m)^version\s*=\s*["\']([^"\']+)["\']',
)


def _env_version() -> str | None:
    """Return stripped ``SOUNDDECK_VERSION`` when set and non-empty.
    RU: Возвращает обрезанный ``SOUNDDECK_VERSION``, если задан и непустой.
    """
    raw = os.getenv(ENV_VERSION)
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def _package_version() -> str | None:
    """Read installed distribution version, else parse ``pyproject.toml``.
    RU: Версия установленного дистрибутива, иначе разбор ``pyproject.toml``.
    """
    try:
        from importlib.metadata import PackageNotFoundError, version

        try:
            return version(PACKAGE_NAME)
        except PackageNotFoundError:
            pass
    except Exception:  # noqa: BLE001
        # importlib.metadata missing/broken — fall through to pyproject.
        # RU: importlib.metadata нет/сломан — дальше pyproject.
        pass

    pyproject = _BASE_DIR / "pyproject.toml"
    try:
        text = pyproject.read_text(encoding="utf-8")
    except OSError:
        return None
    match = _PYPROJECT_VERSION_RE.search(text)
    if match:
        return match.group(1).strip() or None
    return None


def _git_short_sha(*, cwd: Path | None = None) -> str | None:
    """Return short HEAD SHA when git is available and this is a checkout.
    RU: Короткий SHA HEAD, если git доступен и это checkout.
    """
    root = Path(cwd) if cwd is not None else _BASE_DIR
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    sha = (completed.stdout or "").strip()
    return sha or None


@lru_cache(maxsize=1)
def resolve_version() -> str:
    """Resolve the build version string (cached for process lifetime).
    RU: Резолвит строку версии сборки (кэш на жизнь процесса).

    Call ``resolve_version.cache_clear()`` in tests after env changes.
    RU: В тестах после смены env вызывайте ``resolve_version.cache_clear()``.
    """
    env_value = _env_version()
    if env_value is not None:
        return env_value

    package = _package_version()
    if package:
        return package

    sha = _git_short_sha()
    if sha:
        return sha

    logger.debug("Could not resolve SoundDeck version; using %s", UNKNOWN_VERSION)
    return UNKNOWN_VERSION
