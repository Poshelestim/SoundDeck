"""Tests for SOU-24 process restart (localhost ACL, watchdog, queue clears).
RU: Тесты перезапуска процесса SOU-24 (ACL localhost, watchdog, сброс очереди).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from restart_control import (
    ENV_WATCHDOG,
    RESTART_EXIT_CODE,
    bind_host_is_nonlocal,
    client_may_restart,
    env_flag,
    is_loopback_addr,
    restart_armed,
    schedule_process_exit,
)


@pytest.mark.parametrize(
    ("addr", "expected"),
    [
        ("127.0.0.1", True),
        ("::1", True),
        ("localhost", True),
        ("::ffff:127.0.0.1", True),
        ("192.168.1.10", False),
        ("10.0.0.2", False),
        ("172.17.0.1", False),
        ("8.8.8.8", False),
        ("", False),
        (None, False),
        ("not-an-ip", False),
    ],
)
def test_is_loopback_addr(addr, expected):
    """Loopback detection covers IPv4/IPv6/localhost and rejects LAN/Docker bridge.
    RU: Loopback покрывает IPv4/IPv6/localhost и отклоняет LAN/Docker bridge.

    Guards the localhost-only restart ACL (no X-Forwarded-For trust).
    RU: Защищает ACL restart «только localhost» (без доверия X-Forwarded-For).
    """
    assert is_loopback_addr(addr) is expected


def test_bind_host_and_client_may_restart():
    """Non-local clients allowed only when Flask bind is 0.0.0.0/:: (Docker).
    RU: Нелокальные клиенты только при bind Flask на 0.0.0.0/:: (Docker).

    Loopback clients always pass; LAN clients fail on 127.0.0.1 bind.
    RU: Loopback-клиенты всегда проходят; LAN на bind 127.0.0.1 — нет.
    """
    assert bind_host_is_nonlocal("0.0.0.0") is True
    assert bind_host_is_nonlocal("::") is True
    assert bind_host_is_nonlocal("127.0.0.1") is False
    assert bind_host_is_nonlocal(None) is False

    assert client_may_restart("127.0.0.1", "127.0.0.1") is True
    assert client_may_restart("10.0.0.5", "127.0.0.1") is False
    assert client_may_restart("10.0.0.5", "0.0.0.0") is True
    assert client_may_restart("172.17.0.1", "0.0.0.0") is True


def test_env_flag_and_restart_armed(monkeypatch):
    """SOUNDDECK_WATCHDOG truthy values arm restart; unset is safe/off.
    RU: Truthy SOUNDDECK_WATCHDOG вооружает restart; unset — безопасно/выкл.
    """
    monkeypatch.delenv(ENV_WATCHDOG, raising=False)
    assert restart_armed() is False
    assert env_flag(ENV_WATCHDOG) is False

    monkeypatch.setenv(ENV_WATCHDOG, "1")
    assert restart_armed() is True
    monkeypatch.setenv(ENV_WATCHDOG, "true")
    assert restart_armed() is True
    monkeypatch.setenv(ENV_WATCHDOG, "0")
    assert restart_armed() is False


def test_schedule_process_exit_calls_exit_fn(monkeypatch):
    """Timer invokes injectable exit_fn with RESTART_EXIT_CODE (no real _exit).
    RU: Таймер вызывает injectable exit_fn с RESTART_EXIT_CODE (без реального _exit).
    """
    seen: list[int] = []

    def fake_exit(code: int) -> None:
        """Record the exit code instead of killing the pytest process.
        RU: Записывает код выхода вместо убийства процесса pytest.
        """
        seen.append(code)

    schedule_process_exit(delay_sec=0.0, exit_fn=fake_exit)
    # Allow the daemon timer to fire.
    # RU: Даём daemon-таймеру сработать.
    import time

    deadline = time.time() + 2.0
    while not seen and time.time() < deadline:
        time.sleep(0.01)
    assert seen == [RESTART_EXIT_CODE]


def test_api_restart_forbidden_non_loopback(flask_client, monkeypatch):
    """POST /api/system/restart → 403 + restart_forbidden for non-loopback remote.
    RU: POST /api/system/restart → 403 + restart_forbidden для non-loopback remote.

    Default test bind is loopback (FLASK_HOST unset → 127.0.0.1).
    RU: В тестах bind по умолчанию loopback (FLASK_HOST не задан → 127.0.0.1).
    """
    monkeypatch.setenv(ENV_WATCHDOG, "1")
    res = flask_client.post(
        "/api/system/restart",
        environ_overrides={"REMOTE_ADDR": "203.0.113.9"},
    )
    assert res.status_code == 403
    body = res.get_json()
    assert body["ok"] is False
    assert body["code"] == "restart_forbidden"


def test_api_restart_unavailable_without_watchdog(flask_client, monkeypatch):
    """Without SOUNDDECK_WATCHDOG, localhost restart returns 503 (safe failure).
    RU: Без SOUNDDECK_WATCHDOG localhost restart → 503 (безопасный отказ).

    Must not schedule process exit when nothing will relaunch the child.
    RU: Не должен планировать exit процесса, если никто не поднимет ребёнка.
    """
    monkeypatch.delenv(ENV_WATCHDOG, raising=False)
    res = flask_client.post(
        "/api/system/restart",
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert res.status_code == 503
    body = res.get_json()
    assert body["ok"] is False
    assert body["code"] == "restart_unavailable"
    assert ENV_WATCHDOG in body["error"]


def test_api_restart_schedules_exit(flask_client, monkeypatch):
    """Armed localhost POST returns ok + queueClearedOnRestart and schedules exit.
    RU: Armed localhost POST возвращает ok + queueClearedOnRestart и планирует exit.

    schedule_process_exit is mocked so pytest itself is not killed.
    RU: schedule_process_exit замокан, чтобы pytest сам не убивался.
    """
    monkeypatch.setenv(ENV_WATCHDOG, "1")
    calls: list[dict] = []

    def fake_schedule(**kwargs):
        """Capture schedule_process_exit kwargs instead of exiting.
        RU: Ловит kwargs schedule_process_exit вместо выхода.
        """
        calls.append(kwargs)

    monkeypatch.setattr("app.schedule_process_exit", fake_schedule)
    res = flask_client.post(
        "/api/system/restart",
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    assert body["restarting"] is True
    assert body["queueClearedOnRestart"] is True
    assert "messageRu" in body
    assert len(calls) == 1


def test_api_restart_allows_docker_bridge_when_bind_open(tmp_library, monkeypatch):
    """With FLASK_HOST=0.0.0.0, Docker-bridge remote_addr may restart when armed.
    RU: При FLASK_HOST=0.0.0.0 Docker-bridge remote_addr может restart, если armed.
    """
    import app as app_module

    monkeypatch.setenv("FLASK_HOST", "0.0.0.0")
    monkeypatch.setenv(ENV_WATCHDOG, "1")
    upload_dir, db_path, backgrounds_dir = tmp_library
    flask_app = app_module.create_app(
        upload_dir=upload_dir,
        db_path=db_path,
        backgrounds_dir=backgrounds_dir,
        start_bot=False,
    )
    flask_app.config["TESTING"] = True
    client = flask_app.test_client()

    monkeypatch.setattr("app.schedule_process_exit", lambda **_k: None)
    res = client.post(
        "/api/system/restart",
        environ_overrides={"REMOTE_ADDR": "172.17.0.1"},
    )
    assert res.status_code == 200
    assert res.get_json()["restarting"] is True


def test_create_app_clears_in_memory_queue(tmp_library, wav_file_storage):
    """New process/app has empty queue — documents queueClearedOnRestart.
    RU: Новый process/app с пустой очередью — документирует queueClearedOnRestart.
    """
    import app as app_module
    from queue_service import QueueService

    upload_dir, db_path, backgrounds_dir = tmp_library
    app_module.create_app(
        upload_dir=upload_dir,
        db_path=db_path,
        backgrounds_dir=backgrounds_dir,
        start_bot=False,
    )
    # Seed a track + enqueue via the live queue, then rebuild the app.
    # RU: Сидим трек + enqueue в живую очередь, затем пересобираем app.
    track = app_module.sounds.add_track(wav_file_storage("a.wav"), nickname="A")
    app_module.queue.enqueue(track)
    assert app_module.queue.snapshot()["queue"]
    # Simulate relaunch: create_app rebuilds QueueService (in-memory lost).
    # RU: Симулируем relaunch: create_app собирает новый QueueService (память потеряна).
    flask_app = app_module.create_app(
        upload_dir=upload_dir,
        db_path=db_path,
        backgrounds_dir=backgrounds_dir,
        start_bot=False,
    )
    snap = app_module.queue.snapshot()
    assert snap["queue"] == []
    assert snap["nowPlaying"] is None
    assert isinstance(app_module.queue, QueueService)
    # Library (SQLite) survives relaunch.
    # RU: Библиотека (SQLite) переживает relaunch.
    listed = flask_app.test_client().get("/api/tracks").get_json()["tracks"]
    assert any(t["id"] == track["id"] for t in listed)


def test_create_app_scrubs_orphan_uploads_on_relaunch(
    tmp_library, wav_file_storage
):
    """create_app / restart drops orphan uploads left by mid-upload hard kill.
    RU: create_app / restart удаляет сиротские uploads после hard kill mid-upload.

    Committed library files stay; audio with no DB row is deleted on SoundManager open.
    RU: Закоммиченные файлы библиотеки остаются; аудио без строки БД удаляется при open.
    """
    import app as app_module

    upload_dir, db_path, backgrounds_dir = tmp_library
    app_module.create_app(
        upload_dir=upload_dir,
        db_path=db_path,
        backgrounds_dir=backgrounds_dir,
        start_bot=False,
    )
    track = app_module.sounds.add_track(wav_file_storage("ok.wav"), nickname="Ok")
    orphan = Path(upload_dir) / "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.flac"
    orphan.write_bytes(b"fLaC orphan")
    assert orphan.exists()

    app_module.create_app(
        upload_dir=upload_dir,
        db_path=db_path,
        backgrounds_dir=backgrounds_dir,
        start_bot=False,
    )
    assert not orphan.exists()
    assert Path(track["path"]).exists()
    assert app_module.sounds.get_track(track["id"]) is not None


def test_ui_exposes_restart_controls(flask_client):
    """Index HTML wires Перезапуск → POST /api/system/restart with queue warning.
    RU: Index HTML вяжет «Перезапуск» → POST /api/system/restart с предупреждением об очереди.

    Also asserts waitForServerBack poll helper and watchdog hint copy.
    RU: Также проверяет poll-хелпер waitForServerBack и текст про watchdog.
    """
    html = flask_client.get("/").get_data(as_text=True)
    assert 'id="btn-restart"' in html
    assert "/api/system/restart" in html
    assert "Очередь и «сейчас играет»" in html
    assert "run_watchdog.py" in html
    assert "waitForServerBack" in html


def test_watchdog_build_child_env_sets_flag(monkeypatch):
    """Watchdog child env always sets SOUNDDECK_WATCHDOG=1.
    RU: Env ребёнка watchdog всегда ставит SOUNDDECK_WATCHDOG=1.
    """
    from scripts.run_watchdog import build_child_env

    monkeypatch.delenv(ENV_WATCHDOG, raising=False)
    env = build_child_env({"PATH": "/bin", "HOME": "/tmp"})
    assert env[ENV_WATCHDOG] == "1"
    assert env["PATH"] == "/bin"


def test_watchdog_run_once_invokes_app(monkeypatch, tmp_path: Path):
    """run_once spawns python app.py under cwd with watchdog env.
    RU: run_once запускает python app.py в cwd с watchdog env.
    """
    from scripts import run_watchdog as wd

    (tmp_path / "app.py").write_text("# stub\n", encoding="utf-8")
    seen = {}

    class FakeProc:
        """Minimal Popen stand-in returning exit 0.
        RU: Минимальная подставка Popen с выходом 0.
        """

        def wait(self):
            """Return success exit code.
            RU: Возвращает успешный код выхода.
            """
            return 0

    def fake_popen(cmd, cwd=None, env=None):
        """Capture spawn args and return FakeProc.
        RU: Ловит аргументы spawn и возвращает FakeProc.
        """
        seen["cmd"] = cmd
        seen["cwd"] = cwd
        seen["env"] = env
        return FakeProc()

    code = wd.run_once(
        python="/usr/bin/python3",
        cwd=tmp_path,
        env={"FOO": "bar"},
        popen=fake_popen,
    )
    assert code == 0
    assert seen["cmd"] == ["/usr/bin/python3", str(tmp_path / "app.py")]
    assert seen["cwd"] == str(tmp_path)
    assert seen["env"][ENV_WATCHDOG] == "1"
    assert seen["env"]["FOO"] == "bar"


def test_watchdog_loop_relaunches_on_restart_code():
    """watch_loop relaunches while exit code is RESTART_EXIT_CODE, then stops.
    RU: watch_loop перезапускает при RESTART_EXIT_CODE, затем останавливается.
    """
    from scripts import run_watchdog as wd

    codes = [RESTART_EXIT_CODE, RESTART_EXIT_CODE, 0]
    sleeps: list[float] = []

    def run_once_fn():
        """Pop the next scripted child exit code.
        RU: Берёт следующий заскриптованный код выхода ребёнка.
        """
        return codes.pop(0)

    final = wd.watch_loop(
        run_once_fn=run_once_fn,
        sleep_fn=lambda s: sleeps.append(s),
    )
    assert final == 0
    assert len(sleeps) == 2
    assert codes == []


def test_watchdog_loop_stops_on_nonzero_fatal():
    """Non-restart exit codes stop the loop (no relaunch).
    RU: Non-restart коды останавливают цикл (без relaunch).
    """
    from scripts import run_watchdog as wd

    final = wd.watch_loop(run_once_fn=lambda: 1, sleep_fn=lambda _s: None)
    assert final == 1


def test_docker_compose_arms_watchdog():
    """docker-compose.yml sets SOUNDDECK_WATCHDOG and restart: unless-stopped.
    RU: docker-compose.yml ставит SOUNDDECK_WATCHDOG и restart: unless-stopped.
    """
    text = Path("docker-compose.yml").read_text(encoding="utf-8")
    assert "SOUNDDECK_WATCHDOG" in text
    assert "restart: unless-stopped" in text
