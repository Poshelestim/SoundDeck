# SoundDeck Handoff

Date: 2026-12-12 (Europe/Moscow)  
Merged: [PR #8](https://github.com/Poshelestim/SoundDeck/pull/8) (v1 core), [PR #9](https://github.com/Poshelestim/SoundDeck/pull/9) (silent voice / pump)  
`main` tip (as of handoff): `65290fc`  
Plan: Cursor Project store `plans/soundboard.plan.md` (not in this repo)  
Test inventory: Cursor Project store `docs/sounddeck-test-inventory.md` (not in this repo)

---

## 1. Цель

Локальный SoundDeck v1: Flask UI + SQLite/`uploads`, очередь в памяти, Discord voice bot (discord.py + FFmpeg), без auth/slash-команд. Канал из UI, nickname rename, теги. Backlog GitHub issues #1–#7 как дети SOU-1.

Стек без изменений: Flask + SQLite + uploads, discord.py/FFmpeg, localhost, без auth в v1.

---

## 2. Статус

| Область | Статус |
|--------|--------|
| Core library / queue / Flask UI / Discord bot (SOU-3, SOU-5, SOU-6) | **Done** — merged [PR #8](https://github.com/Poshelestim/SoundDeck/pull/8) |
| Discord Developer Portal / token / FFmpeg (SOU-2) | **Done** — portal/bot locally: token in `.env`, FFmpeg installed, bot online |
| Silent Discord voice + queue pump (follow-up to SOU-2/6) | **Done** — merged [PR #9](https://github.com/Poshelestim/SoundDeck/pull/9); root cause was `davey` 0.2 |
| Discord OAuth (SOU-4 / issue #3) | **Queued** — deferred |
| Docker / install (SOU-7 / issue #6) | **Queued** |
| README polish (SOU-8 / issue #7) | **Queued** |
| Тесты | **Актуальны** after #9 (`test_bot.py` schedule_pump / FFmpeg assertions); Selenium UI test often **skipped** in cloud CI |

**UI note:** ▶ next to a track = **browser preview**; Discord playback goes through **«В очередь»** (enqueue), not the preview button.

---

## 3. Файлы

Ключевые в репо `Poshelestim/SoundDeck`:

| Файл | Роль |
|------|------|
| `app.py` | Flask app, JSON API, delete/rename/queue/discord routes |
| `sound_manager.py` | SQLite tracks, upload/rename/tags, unlink-before-commit delete |
| `queue_service.py` | In-memory queue + nowPlaying; title updates on rename |
| `bot.py` | DiscordBotService: join/play/skip/stop, `release_current_for_delete`, `_schedule_pump`, `_ensure_opus`, FFmpeg `-nostdin`/`-vn` |
| `templates/index.html` | UI: library, queue, askText modal, ▶ preview vs «В очередь» |
| `tests/` | `test_api`, `test_bot`, `test_queue_service`, `test_sound_manager`, `test_four_bugs`, `test_ui_tags_modal` |
| `requirements.txt`, `.env.example`, `README.md`, `pytest.ini` | deps (`davey>=0.1.7,<0.2`) / config / docs / pytest |

Store (не в git): plan, preferences, test inventory, handoff source in Cursor Project store. This file is the repo mirror.

---

## 4. Что поменяли и зачем

- **v1 core (PR #8):** Flask + SQLite + uploads + Discord playback + UI queue/library/tags; hang fix (lazy Discord client / `create_app(start_bot=False)`); rename/tags via in-page `askText`; delete/skip/env/rename/Stop/nudge races (`release_current_for_delete`, `_wake_after_stop`); bilingual EN/`RU:` tests.
- **Silent voice + pump (PR #9):** pin `davey>=0.1.7,<0.2` (0.2.0 + discord.py 2.7.1 → green speaking, no audio / DAVE key mismatch); `_schedule_pump` uses `create_task` on bot loop, `run_coroutine_threadsafe` off-loop (avoids heartbeat deadlock); `_ensure_opus` loads bundled libopus at `start()`; `FFmpegPCMAudio` with `before_options="-nostdin"`, `options="-vn"`; regressions in `tests/test_bot.py`.
- **Local Discord setup (SOU-2):** Developer Portal bot created; token in local `.env` (not committed); FFmpeg installed; bot online.

---

## 5. Что не сработало и почему — явно: не сработало

1. **Не сработало: первый прогон Bugbot-фиксов на локальном self-hosted** — машина ушла offline mid-start → cloud-retry; позже local снова online.
2. **Не сработало (исторически): live Discord sound до pin davey** — portal/token/FFmpeg/bot были настроены локально, но listeners слышали тишину при зелёном speaking; **root cause `davey` 0.2** — закрыто в PR #9. Discord Developer Portal task **done**; не считать unfinished hear-check блокером handoff.
3. **Не сработало: стабильный Selenium в cloud CI** — Chrome WebDriver часто отсутствует → `test_ui_tags_modal` **skipped**; локально на Windows иногда полный green.
4. **Не сработало: GitHub Projects API для backlog** — нет доступа; backlog из TSV (Cursor Project store) и Cursor tracker.
5. **Не сработало: один проход «починить и забыть» delete** — серия гонок до tip PR #8; уроки: pytest green ≠ нет гонок.
6. **Не сработало: держать локальный checkout всегда на tip** — бывало отставание до явного pull.
7. **Не сработало: CI checks на PR #8/#9** — нет reported GitHub Actions / status checks; merge опирается на локальный pytest.
8. **Не закрыто (medium, polish):** параллельный upload → сырой SQLite `IntegrityError` (HTML 500); `PATCH nickname`+битые `tags` — никнейм уже закоммичен при 400 на tags.
9. **Не закрыто (low):** `Leave` оставляет `_stop_requested=True` до Join; Flask читает `VoiceClient` status cross-thread.
10. **Не закрыто (medium):** `nudge_playback()` глобально снимает `_hold_advance` — нужен refcount/generation hold.
11. **Не закрыто (medium, fail-path):** в `release_current_for_delete` порядок remove/stop/wait и mid-pump `pop_next` без requeue — follow-up polish delete, не текущий blocker.

---

## 6. План и текущий / следующий шаг

**План (кратко):** v1 localhost soundboard → Discord playback → (позже) README / Docker / OAuth.

**Текущий шаг:** core + Discord portal/smoke path landed on `main` (`65290fc`); handoff refreshed after PR #9.

**Следующий шаг (queued backlog):**
1. **SOU-8 / issue #7** — README polish (setup, Discord bot, FFmpeg, run).
2. **SOU-7 / issue #6** — Docker / install template.
3. **SOU-4 / issue #3** — Discord OAuth — **deferred** until after docs/install polish.

Optional polish (не блокеры): IntegrityError JSON, hold refcount, release fail-path — см. §5.
