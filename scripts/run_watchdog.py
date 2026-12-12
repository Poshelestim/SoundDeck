#!/usr/bin/env python3
"""Watchdog launcher for SoundDeck (SOU-24): relaunch app.py after restart exit.
RU: Watchdog-лаунчер SoundDeck (SOU-24): перезапуск app.py после restart-exit.

Prefer this over fragile in-process restart. Child exit code
``restart_control.RESTART_EXIT_CODE`` (75) → relaunch; any other code → stop.
Sets ``SOUNDDECK_WATCHDOG=1`` so ``POST /api/system/restart`` is armed.
RU: Предпочтительнее хрупкого in-process restart. Код выхода ребёнка
``restart_control.RESTART_EXIT_CODE`` (75) → relaunch; любой другой → стоп.
Ставит ``SOUNDDECK_WATCHDOG=1``, чтобы ``POST /api/system/restart`` был вооружён.

In-memory queue and nowPlaying clear on every relaunch (by design).
RU: Очередь и nowPlaying в памяти сбрасываются при каждом relaunch (by design).

Usage / Запуск::

    python scripts/run_watchdog.py
    # or / или:
    python -m scripts.run_watchdog
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

# Allow importing restart_control from the repo root when run as a script.
# RU: Импорт restart_control из корня репо при запуске как скрипта.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from restart_control import ENV_WATCHDOG, RESTART_EXIT_CODE  # noqa: E402

# Brief pause between relaunches so ports can release.
# RU: Короткая пауза между relaunch, чтобы порт успел освободиться.
RELAUNCH_DELAY_SEC = 0.5


def build_child_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """Copy env and mark the child as watchdog-managed.
    RU: Копирует env и помечает ребёнка как управляемого watchdog.
    """
    env = dict(base if base is not None else os.environ)
    env[ENV_WATCHDOG] = "1"
    return env


def run_once(
    *,
    python: str | None = None,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    popen: type = subprocess.Popen,
) -> int:
    """Spawn ``app.py`` once and return its exit code.
    RU: Один раз запускает ``app.py`` и возвращает код выхода.

    ``popen`` is injectable for unit tests.
    RU: ``popen`` подменяется в unit-тестах.
    """
    exe = python or sys.executable
    workdir = cwd or _ROOT
    child_env = build_child_env(env)
    proc = popen(
        [exe, str(workdir / "app.py")],
        cwd=str(workdir),
        env=child_env,
    )
    return int(proc.wait())


def watch_loop(
    *,
    max_restarts: int | None = None,
    sleep_fn=time.sleep,
    run_once_fn=run_once,
) -> int:
    """Relaunch while the child exits with ``RESTART_EXIT_CODE``.
    RU: Перезапускает, пока ребёнок выходит с ``RESTART_EXIT_CODE``.

    Returns the final non-restart exit code (or 0 if stopped by max_restarts).
    ``max_restarts`` limits relaunch count (None = unlimited); useful in tests.
    RU: Возвращает финальный non-restart код (или 0 при стопе по max_restarts).
    ``max_restarts`` ограничивает число relaunch (None = без лимита); удобно в тестах.
    """
    relaunches = 0
    while True:
        code = int(run_once_fn())
        if code != RESTART_EXIT_CODE:
            return code
        relaunches += 1
        if max_restarts is not None and relaunches > max_restarts:
            return 0
        print(
            f"sounddeck watchdog: restart exit {code}; relaunching "
            f"(#{relaunches})…",
            flush=True,
        )
        sleep_fn(RELAUNCH_DELAY_SEC)


def main(argv: list[str] | None = None) -> int:
    """CLI entry: run the watchdog loop until a non-restart exit.
    RU: CLI: крутит watchdog-цикл до non-restart выхода.
    """
    _ = argv  # reserved for future flags / зарезервировано под флаги
    print(
        "sounddeck watchdog: starting app.py "
        f"(restart exit={RESTART_EXIT_CODE}, {ENV_WATCHDOG}=1)",
        flush=True,
    )
    return watch_loop()


if __name__ == "__main__":
    raise SystemExit(main())
