# SoundDeck Handoff

Date: 2026-12-11 (Europe/Moscow)  
PR: https://github.com/Poshelestim/SoundDeck/pull/8  
Branch: `cursor/sounddeck-v1-d0f0`  
Tip (as of handoff): `013ebb2`  
Plan: Cursor Project store `plans/soundboard.plan.md` (not in this repo)  
Test inventory: Cursor Project store `docs/sounddeck-test-inventory.md` (not in this repo)

---

## 1. Цель

Локальный SoundDeck v1: Flask UI + SQLite/`uploads`, очередь в памяти, Discord voice bot (discord.py + FFmpeg), без auth/slash-команд. Канал из UI, nickname rename, теги. Backlog GitHub issues #1–#7 как дети SOU-1.

---

## 2. Статус

| Область | Статус |
|--------|--------|
| Core library / queue / Flask UI / Discord bot (SOU-3, SOU-5, SOU-6) | **For review** — открыт PR #8 |
| Discord Developer Portal / token / live smoke (SOU-2) | **Queued** — ждёт токен и FFmpeg smoke |
| Discord OAuth (SOU-4) | **Queued** — отложено после core |
| Docker / install (SOU-7) | **Queued** |
| README polish (SOU-8) | **Queued** |
| Тесты | **Актуальны**: 88 collected; локально 88 passed (0 skip на машине с Selenium path) / CI часто 87 + 1 skip Selenium |

PR #8 ждёт review/merge. Багфиксы delete/skip/env/rename/Stop/nudge и bilingual-тесты в ветке.

---

## 3. Файлы

Ключевые в репо `Poshelestim/SoundDeck`:

| Файл | Роль |
|------|------|
| `app.py` | Flask app, JSON API, delete/rename/queue/discord routes |
| `sound_manager.py` | SQLite tracks, upload/rename/tags, unlink-before-commit delete |
| `queue_service.py` | In-memory queue + nowPlaying; title updates on rename |
| `bot.py` | DiscordBotService: join/play/skip/stop, `release_current_for_delete`, `_wake_after_stop` |
| `templates/index.html` | UI: library, queue, askText modal, stop preview on delete |
| `tests/` | `test_api`, `test_bot`, `test_queue_service`, `test_sound_manager`, `test_four_bugs`, `test_ui_tags_modal` |
| `requirements.txt`, `.env.example`, `README.md`, `pytest.ini` | deps / config / docs / pytest |

Store (не в git): plan, preferences, test inventory, этот handoff (исходник в Cursor Project store).

---

## 4. Что поменяли и зачем

- **v1 core**: Flask + SQLite + uploads + Discord playback + UI queue/library/tags.
- **Hang fix**: lazy Discord client + `create_app(start_bot=False)` в тестах (import не блокировался на asyncio.Lock).
- **Rename/Tags UI**: in-page `askText` вместо `window.prompt`.
- **Bugbot delete**: skip только для текущего playing/paused; unlink до DB commit.
- **Follow-ups**: PermissionError → JSON 409; невалидный Discord env не валит старт; rename обновляет title в очереди; skip/release до unlink.
- **Races**: `release_current_for_delete` (hold, wait after/FFmpeg, затем unlink, nudge); `_wake_after_stop` чтобы enqueue после Stop не залипал; fail-closed на ошибке release; nudge даже при 409 после release.
- **Тесты**: bilingual EN/`RU:` docstring’и; регрессии на баги выше (в т.ч. `test_four_bugs.py`).

---

## 5. Что не сработало и почему — явно: не сработало

1. **Не сработало: первый прогон Bugbot-фиксов на локальном self-hosted** — машина ушла offline mid-start → пришлось cloud-retry; позже local снова online для push/pytest.
2. **Не сработало: live Discord smoke end-to-end** — нет настроенного `DISCORD_TOKEN` / portal / подтверждённого FFmpeg smoke в этом Project; юнит-тесты с моками, не живой voice.
3. **Не сработало: стабильный Selenium в cloud CI** — Chrome WebDriver часто отсутствует → `test_ui_tags_modal` **skipped**; локально на Windows иногда все 88 green.
4. **Не сработало: GitHub Projects API для backlog** — нет доступа к Projects API; backlog взят из TSV upload `SoundDeck - Backlog.tsv` (Cursor Project store) и заведён в Cursor tracker.
5. **Не сработало: один проход «починить и забыть» delete** — после первых фиксов Bugbot/review находили новые гонки (skip без wait FFmpeg, double-pump, release fail → всё равно unlink, 409 без nudge); потребовалась серия коммитов/`amend` до `013ebb2`.
6. **Не сработало: держать локальный checkout всегда на tip** — бывало отставание (например `29c1316` без Bugbot `7fa3cd2`) до явного pull.
7. **Не сработало: считать delete «закрытым» после `9eb4bfd`** — повторный review (Bugbot + ручной) нашёл ещё high: (a) `remove_track` до unlink → 409 рассинхрон queue/library; (b) release только при playing/paused → idle `nowPlaying` пропускал wait; (c) hold снимался до unlink → re-pump того же файла; (d) Stop во время hold залипал `_stop_requested`. Закрыто в `18eae20` + регрессии/`amend` `013ebb2`; уроки: pytest green ≠ нет гонок; нужен отдельный проход на окна между треками и fail-пути 409.
8. **Не сработало: CI checks на PR #8** — на head нет reported GitHub Actions / status checks; merge опирается на локальный pytest, не на зелёный PR CI.
9. **Не закрыто (medium, не merge-blocker):** параллельный upload → сырой SQLite `IntegrityError` (HTML 500, не JSON); `PATCH nickname`+битые `tags` — никнейм уже закоммичен при 400 на tags. Оставить follow-up после merge / SOU polish.
10. **Не закрыто (low):** `Leave` оставляет `_stop_requested=True` до Join; Flask читает `VoiceClient` status cross-thread (`threaded=True`) — типичный риск discord.py, не воспроизводился как стабильный баг.
11. **Не закрыто (medium):** `nudge_playback()` глобально снимает `_hold_advance` — параллельный DELETE не-текущего трека (`app.run(..., threaded=True)`) может открыть окно re-pump / enqueue того же файла, пока другой запрос ещё делает unlink текущего. Нужен refcount/generation hold, не один bool.
12. **Не закрыто (medium, fail-path):** в `release_current_for_delete` `remove_track` идёт до `stop()`/wait — при ошибке release очередь уже пуста, retry не видит `was_current` → цикл 409, пока FFmpeg держит файл; плюс mid-pump `pop_next` при hold/stop (`bot.py` после pop) сбрасывает item без requeue → тихий skip трека. Не merge-blocker; follow-up после merge / polish delete.

---

## 6. План и текущий / следующий шаг

**План (кратко):** v1 localhost soundboard → Discord playback → (позже) OAuth / Docker / README.

**Текущий шаг:** review и merge [PR #8](https://github.com/Poshelestim/SoundDeck/pull/8); SOU-3/5/6 в For Review.

**Следующий шаг:** после merge (или параллельно по желанию Nik) — SOU-2: Discord Developer Portal + token + FFmpeg live smoke на `c:\Projects\SoundDeck-1`; затем SOU-7 Docker/install и SOU-8 README; OAuth (SOU-4) после стабильного core.
