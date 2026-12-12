"""UI contract + optional Selenium coverage for Delete askConfirm message box (SOU-42).
RU: Контракт UI + опциональный Selenium для message box удаления askConfirm (SOU-42).
"""

from __future__ import annotations

import io
import re
import threading
from urllib.request import urlopen

import pytest
from werkzeug.serving import make_server

from tests.helpers import make_wav_bytes


def _html(flask_client) -> str:
    """Fetch the index HTML as a UTF-8 string.
    RU: Загружает HTML главной страницы как UTF-8 строку.
    """
    res = flask_client.get("/")
    assert res.status_code == 200
    return res.data.decode("utf-8")


def test_askconfirm_modal_markup_and_delete_handler(flask_client):
    """Index HTML exposes askConfirm message box and Delete uses it (not window.confirm).
    RU: HTML главной содержит askConfirm message box; Delete использует его (не window.confirm).
    """
    html = _html(flask_client)

    assert 'id="confirm-modal"' in html
    assert 'id="confirm-modal-title"' in html
    assert 'id="confirm-modal-message"' in html
    assert 'id="confirm-modal-ok"' in html
    assert 'id="confirm-modal-cancel"' in html
    assert "function askConfirm" in html
    assert "function closeConfirmModal" in html
    assert "await askConfirm(" in html

    # Delete button path must await askConfirm before DELETE.
    # RU: Путь кнопки Delete должен await askConfirm до DELETE.
    assert 'data-act="delete"' in html
    assert re.search(
        r'data-act="delete"[\s\S]*?await askConfirm\(\{',
        html,
    )
    assert re.search(
        r'await askConfirm\(\{[\s\S]*?title:\s*"Удалить трек"',
        html,
    )
    assert 'method: "DELETE"' in html

    # No live window.confirm(...) on the delete handler (LUFS may still use confirm).
    # RU: Нет живого window.confirm(...) в обработчике delete (LUFS может ещё использовать confirm).
    delete_handler = re.search(
        r"""querySelector\(\s*['"]\[data-act="delete"\]['"]\s*\)\.onclick\s*=\s*async\s*\(\)\s*=>\s*\{([\s\S]*?)\n\s*\};""",
        html,
    )
    assert delete_handler is not None
    assert re.search(r'(?<![\w.])confirm\s*\(', delete_handler.group(1)) is None
    assert "askConfirm" in delete_handler.group(1)


def test_delete_api_still_removes_track(flask_client):
    """Confirm UI is client-side only; DELETE API still removes the track.
    RU: Confirm UI только на клиенте; DELETE API по-прежнему удаляет трек.
    """
    created = flask_client.post(
        "/api/tracks",
        data={
            "file": (io.BytesIO(make_wav_bytes()), "bye.wav"),
            "nickname": "ConfirmDelete",
            "tags": "tmp",
        },
        content_type="multipart/form-data",
    )
    assert created.status_code == 201
    track_id = created.get_json()["track"]["id"]

    deleted = flask_client.delete(f"/api/tracks/{track_id}")
    assert deleted.status_code == 200
    assert deleted.get_json()["ok"] is True

    listing = flask_client.get("/api/tracks")
    assert listing.status_code == 200
    ids = [t["id"] for t in listing.get_json()["tracks"]]
    assert track_id not in ids


@pytest.fixture
def live_app_url(tmp_library):
    """Background Werkzeug server for Selenium (bot not started).
    RU: Фоновый Werkzeug-сервер для Selenium (бот не запускается).
    """
    import app as app_module

    upload_dir, db_path, _backgrounds_dir = tmp_library
    flask_app = app_module.create_app(
        upload_dir=upload_dir,
        db_path=db_path,
        start_bot=False,
    )
    flask_app.config["TESTING"] = True

    with flask_app.test_client() as client:
        res = client.post(
            "/api/tracks",
            data={
                "file": (io.BytesIO(make_wav_bytes()), "live-del.wav"),
                "nickname": "DeleteSeed",
                "tags": "seed",
            },
            content_type="multipart/form-data",
        )
        assert res.status_code == 201

    server = make_server("127.0.0.1", 0, flask_app, threaded=True)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    with urlopen(url + "/") as resp:
        assert resp.status == 200
    yield url
    server.shutdown()


@pytest.mark.timeout(30)
def test_selenium_delete_confirm_modal(live_app_url):
    """Selenium: cancel keeps the track; OK in askConfirm deletes it.
    RU: Selenium: отмена сохраняет трек; OK в askConfirm удаляет его.
    """
    selenium = pytest.importorskip("selenium")
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait

    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1400,1000")

    try:
        driver = webdriver.Chrome(options=options)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Chrome WebDriver unavailable: {exc}")

    wait = WebDriverWait(driver, 12)

    def track_names():
        """Read library track display names from the DOM.
        RU: Читает отображаемые имена треков библиотеки из DOM.
        """
        return [
            el.text
            for el in driver.find_elements(By.CSS_SELECTOR, "#track-list > li.item .name")
        ]

    try:
        driver.get(live_app_url + "/")
        wait.until(
            EC.presence_of_element_located(
                (By.CSS_SELECTOR, '#track-list > li.item [data-act="delete"]')
            )
        )
        assert "DeleteSeed" in track_names()

        # Cancel path: message box opens then closes without deleting.
        # RU: Путь отмены: message box открывается и закрывается без удаления.
        driver.find_element(By.CSS_SELECTOR, '#track-list > li.item [data-act="delete"]').click()
        wait.until(EC.visibility_of_element_located((By.ID, "confirm-modal-message")))
        assert "open" in driver.find_element(By.ID, "confirm-modal").get_attribute("class")
        message = driver.find_element(By.ID, "confirm-modal-message").text
        assert "DeleteSeed" in message
        driver.find_element(By.ID, "confirm-modal-cancel").click()
        wait.until(EC.invisibility_of_element_located((By.CSS_SELECTOR, "#confirm-modal.open")))
        assert "DeleteSeed" in track_names()

        # OK path: confirm deletes the track from the library list.
        # RU: Путь OK: подтверждение удаляет трек из списка библиотеки.
        driver.find_element(By.CSS_SELECTOR, '#track-list > li.item [data-act="delete"]').click()
        wait.until(EC.visibility_of_element_located((By.ID, "confirm-modal-ok")))
        driver.find_element(By.ID, "confirm-modal-ok").click()
        wait.until(lambda _d: "DeleteSeed" not in track_names())
        wait.until(EC.invisibility_of_element_located((By.CSS_SELECTOR, "#confirm-modal.open")))
    finally:
        driver.quit()
