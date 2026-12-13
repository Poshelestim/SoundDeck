"""Tests for build/version resolution and API exposure (SOU-68).
RU: Тесты резолва сборки/версии и поля в API (SOU-68).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from version_info import (
    ENV_VERSION,
    UNKNOWN_VERSION,
    _git_short_sha,
    _package_version,
    resolve_version,
)


@pytest.fixture(autouse=True)
def _clear_version_cache():
    """Clear resolve_version LRU cache between tests.
    RU: Сбрасывает LRU-кэш resolve_version между тестами.
    """
    resolve_version.cache_clear()
    yield
    resolve_version.cache_clear()


def test_resolve_version_prefers_env(monkeypatch):
    """SOUNDDECK_VERSION env wins over package/git.
    RU: Env SOUNDDECK_VERSION важнее package/git.
    """
    monkeypatch.setenv(ENV_VERSION, "  ghcr-sha-abc1234  ")
    assert resolve_version() == "ghcr-sha-abc1234"


def test_resolve_version_ignores_blank_env(monkeypatch):
    """Blank SOUNDDECK_VERSION falls through to package or git.
    RU: Пустой SOUNDDECK_VERSION уходит к package или git.
    """
    monkeypatch.setenv(ENV_VERSION, "   ")
    # With blank env, we should still get *something* from package or git in-repo.
    # RU: При пустом env в репо всё равно получим что-то из package или git.
    value = resolve_version()
    assert value
    assert value != "   "


def test_resolve_version_package_before_git(monkeypatch):
    """When env unset, package version is preferred over git SHA.
    RU: Без env версия пакета важнее git SHA.
    """
    monkeypatch.delenv(ENV_VERSION, raising=False)
    monkeypatch.setattr(
        "version_info._package_version",
        lambda: "9.9.9-test",
    )
    monkeypatch.setattr(
        "version_info._git_short_sha",
        lambda **_kwargs: "deadbee",
    )
    assert resolve_version() == "9.9.9-test"


def test_resolve_version_git_when_no_package(monkeypatch):
    """Without env/package, short git SHA is used.
    RU: Без env/package используется короткий git SHA.
    """
    monkeypatch.delenv(ENV_VERSION, raising=False)
    monkeypatch.setattr("version_info._package_version", lambda: None)
    monkeypatch.setattr(
        "version_info._git_short_sha",
        lambda **_kwargs: "cafe012",
    )
    assert resolve_version() == "cafe012"


def test_resolve_version_unknown_fallback(monkeypatch):
    """Last resort is ``unknown`` when nothing else is available.
    RU: Крайний случай — ``unknown``, если больше ничего нет.
    """
    monkeypatch.delenv(ENV_VERSION, raising=False)
    monkeypatch.setattr("version_info._package_version", lambda: None)
    monkeypatch.setattr("version_info._git_short_sha", lambda **_kwargs: None)
    assert resolve_version() == UNKNOWN_VERSION


def test_package_version_reads_pyproject():
    """``_package_version`` returns a non-empty string from this repo.
    RU: ``_package_version`` возвращает непустую строку из этого репо.
    """
    value = _package_version()
    assert value is not None
    assert len(value) >= 1
    # pyproject.toml currently pins 1.0.0 — tolerate future bumps.
    # RU: В pyproject.toml сейчас 1.0.0 — допускаем будущие бампы.
    assert value[0].isdigit()


def test_git_short_sha_in_checkout():
    """In a normal git checkout, short SHA is available.
    RU: В обычном git checkout короткий SHA доступен.
    """
    sha = _git_short_sha(cwd=Path(__file__).resolve().parents[1])
    assert sha is not None
    assert 4 <= len(sha) <= 40
    assert all(c in "0123456789abcdef" for c in sha.lower())


def test_settings_api_includes_version(flask_client, monkeypatch):
    """GET /api/settings exposes top-level ``version`` (SOU-68).
    RU: GET /api/settings отдаёт top-level ``version`` (SOU-68).
    """
    monkeypatch.setenv(ENV_VERSION, "api-version-test")
    resolve_version.cache_clear()
    res = flask_client.get("/api/settings")
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    assert body["version"] == "api-version-test"
    assert "settings" in body


def test_index_renders_version_footer(flask_client, monkeypatch):
    """Index HTML includes the discreet build footer with resolved version.
    RU: Index HTML содержит discreet footer сборки с резолвнутой версией.
    """
    monkeypatch.setenv(ENV_VERSION, "ui-footer-1.2.3")
    resolve_version.cache_clear()
    res = flask_client.get("/")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert 'id="build-version"' in html
    assert 'id="build-version-value"' in html
    assert "ui-footer-1.2.3" in html
    assert "Сборка / Build:" in html
