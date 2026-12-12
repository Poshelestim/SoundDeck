"""Localhost-only process restart helpers for SoundDeck (SOU-24).
RU: Хелперы перезапуска процесса SoundDeck только с localhost (SOU-24).

The Flask+Discord app is a single process. Restart means exit so an outer
watchdog (``scripts/run_watchdog.py``) or Docker ``restart: unless-stopped``
can relaunch it. In-memory queue and nowPlaying are always cleared.
RU: Flask+Discord — один процесс. Restart = выход, чтобы внешний watchdog
(``scripts/run_watchdog.py``) или Docker ``restart: unless-stopped`` поднял
снова. Очередь и nowPlaying в памяти всегда сбрасываются.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import threading
from typing import Callable

logger = logging.getLogger("sounddeck.restart")

# Exit code that tells ``scripts/run_watchdog.py`` to relaunch (not a fatal stop).
# RU: Код выхода, по которому ``scripts/run_watchdog.py`` перезапускает (не фатальный стоп).
RESTART_EXIT_CODE = 75

# Set to 1/true by the watchdog (or Docker Compose) so /api/system/restart is armed.
# Without it, localhost POST returns 503 instead of exiting bare ``python app.py``.
# RU: Ставит watchdog (или Docker Compose) в 1/true, чтобы /api/system/restart был вооружён.
# Без него localhost POST вернёт 503 вместо выхода из голого ``python app.py``.
ENV_WATCHDOG = "SOUNDDECK_WATCHDOG"

# Delay so the HTTP response can flush before the process exits.
# RU: Задержка, чтобы HTTP-ответ успел уйти до выхода процесса.
DEFAULT_EXIT_DELAY_SEC = 0.35


def env_flag(name: str, default: bool = False) -> bool:
    """Parse a truthy env flag (1/true/yes/on); missing → ``default``.
    RU: Парсит truthy-флаг из env (1/true/yes/on); нет переменной → ``default``.

    Used for ``SOUNDDECK_WATCHDOG`` and any future restart-related toggles.
    RU: Для ``SOUNDDECK_WATCHDOG`` и будущих флагов restart.
    """
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def restart_armed() -> bool:
    """True when an outer relauncher is expected (watchdog or Compose).
    RU: True, когда ожидается внешний relauncher (watchdog или Compose).

    ``POST /api/system/restart`` returns 503 unless this is True — safe failure
    so bare ``python app.py`` is not killed with nobody to relaunch it.
    RU: ``POST /api/system/restart`` даёт 503, пока это False — безопасный отказ,
    чтобы голый ``python app.py`` не убивался без relauncher.
    """
    return env_flag(ENV_WATCHDOG, default=False)


def bind_host_is_nonlocal(bind_host: str | None) -> bool:
    """True when Flask is intentionally listening beyond loopback (e.g. Docker 0.0.0.0).
    RU: True, когда Flask слушает шире loopback (напр. Docker 0.0.0.0).

    Wildcard binds only: ``0.0.0.0``, ``::``, ``[::]``. A specific LAN IP is
    treated as "local bind" for restart ACL (still loopback-clients-only).
    RU: Только wildcard: ``0.0.0.0``, ``::``, ``[::]``. Конкретный LAN IP
    для ACL restart считается «локальным bind» (по-прежнему только loopback-клиенты).
    """
    host = (bind_host or "127.0.0.1").strip().lower()
    return host in {"0.0.0.0", "::", "[::]"}


def client_may_restart(remote_addr: str | None, bind_host: str | None = None) -> bool:
    """Localhost clients always; non-local only when bind is 0.0.0.0/:: (Docker/VPS).
    RU: Localhost всегда; нелокальные — только если bind 0.0.0.0/:: (Docker/VPS).

    Matches the v1 trust model: loopback bind ⇒ loopback-only control; open bind
    ⇒ same unauthenticated surface as the rest of the API. Docker published-port
    clients often show as the bridge gateway (e.g. 172.17.0.1), not 127.0.0.1 —
    hence the open-bind exception.
    RU: Как модель доверия v1: loopback-bind ⇒ только localhost; открытый bind
    ⇒ та же поверхность без auth, что и остальной API. Клиенты через Docker
    published-port часто видны как bridge gateway (напр. 172.17.0.1), не 127.0.0.1 —
    отсюда исключение для open-bind.
    """
    if is_loopback_addr(remote_addr):
        return True
    return bind_host_is_nonlocal(bind_host)


def is_loopback_addr(addr: str | None) -> bool:
    """Return True if ``addr`` is IPv4/IPv6 loopback (localhost-only control).
    RU: True, если ``addr`` — IPv4/IPv6 loopback (управление только с localhost).

    Accepts ``127.0.0.1``, ``::1``, ``localhost``, and IPv4-mapped
    ``::ffff:127.0.0.1``. Rejects empty/invalid addresses and LAN/Docker-bridge
    IPs. Does not trust ``X-Forwarded-For`` (spoofable).
    RU: Принимает ``127.0.0.1``, ``::1``, ``localhost`` и IPv4-mapped
    ``::ffff:127.0.0.1``. Пустые/битые адреса и LAN/Docker-bridge отклоняются.
    ``X-Forwarded-For`` не доверяем (подделывается).
    """
    if not addr:
        return False
    # Strip zone id for IPv6 link-local forms if ever present (e.g. fe80::1%lo).
    # RU: Срезаем zone id у IPv6 link-local, если вдруг встретится (напр. fe80::1%lo).
    host = addr.split("%", 1)[0].strip()
    if host in {"localhost", "::ffff:127.0.0.1"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def schedule_process_exit(
    *,
    code: int = RESTART_EXIT_CODE,
    delay_sec: float = DEFAULT_EXIT_DELAY_SEC,
    exit_fn: Callable[[int], None] | None = None,
) -> None:
    """Schedule ``os._exit(code)`` on a daemon timer after ``delay_sec``.
    RU: Планирует ``os._exit(code)`` на daemon-таймере через ``delay_sec``.

    Uses ``os._exit`` (not ``sys.exit``) so Flask worker threads cannot block
    shutdown. Default ``code`` is ``RESTART_EXIT_CODE`` (75) for the watchdog.
    ``exit_fn`` is injectable for tests (default ``os._exit``) so pytest never
    kills itself. Delay gives the HTTP response time to flush to the client.
    RU: ``os._exit`` (не ``sys.exit``), чтобы потоки Flask не блокировали
    shutdown. По умолчанию ``code`` = ``RESTART_EXIT_CODE`` (75) для watchdog.
    ``exit_fn`` подменяется в тестах (по умолчанию ``os._exit``), чтобы pytest
    не убивал сам себя. Delay даёт HTTP-ответу время уйти клиенту.
    """
    stopper = exit_fn or os._exit

    def _exit() -> None:
        """Exit the process after the response flush window.
        RU: Выходит из процесса после окна сброса ответа.
        """
        logger.info("SoundDeck restart: exiting with code %s", code)
        stopper(code)

    # Daemon timer: does not keep the process alive if something else exits first.
    # RU: Daemon-таймер: не удерживает процесс, если кто-то ещё вышел раньше.
    timer = threading.Timer(max(0.0, float(delay_sec)), _exit)
    timer.daemon = True
    timer.start()
