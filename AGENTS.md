# AGENTS.md

SoundDeck — local Discord soundboard: one process = Flask (UI + JSON API) + discord.py voice bot + SQLite library + in-memory queue. Python 3.10+, dependencies managed with **uv**.

## Commands

| Task | Command |
|------|---------|
| Deps (creates `.venv` from `uv.lock`) | `uv sync` |
| Run, preferred (watchdog relaunch, SOU-24) | `uv run python scripts/run_watchdog.py` |
| Run, bare (no auto-relaunch) | `uv run python app.py` → http://127.0.0.1:5000 |
| Tests (offline, no token needed) | `uv run pytest -q` |
| Lint | `uv run ruff check .` |
| Docker (preferred deploy) | `docker compose up -d --build` |

FFmpeg must be on PATH (Discord playback + loudness). Without `DISCORD_TOKEN` in `.env` the library/queue UI still works; Discord controls stay disabled. Copy `.env.example` → `.env` first.

## Where things live

| File | Role |
|------|------|
| `app.py` | Flask app factory `create_app(...)` (pass `start_bot=False` in tests), all JSON API routes |
| `sound_manager.py` | SQLite library: upload (SHA-256 dedupe), nickname rename, tags, volume, delete |
| `queue_service.py` | In-memory queue + nowPlaying — lost on restart by design |
| `bot.py` | `DiscordBotService`: join/play/skip/stop, queue pump, auto-leave empty VC |
| `loudness.py`, `media_duration.py` | FFmpeg loudnorm/LUFS; ffprobe duration |
| `queue_autofill.py`, `restart_control.py` | Autoplay pick → direct now-playing; restart via exit code **75** |
| `version_info.py` | Build/version string (`SOUNDDECK_VERSION` → package → git SHA → `unknown`) for UI footer + `GET /api/settings` |
| `templates/index.html` | Single-page UI (product copy is Russian) |
| `scripts/` | `run_watchdog.py` (sets `SOUNDDECK_WATCHDOG=1`), `migrate_to_data_dir.py` |
| `tests/` | pytest; `conftest.py` holds all hermetic fixtures |
| `data/` | Local defaults: `sounddeck.db`, `uploads/`, `backgrounds/` (gitignored; override via `SOUNDDECK_*` env) |

Read the docs before changing their area — this file only points to them:
- `docs/API.md` — REST API reference (every route, errors, pagination)
- `docs/CONSTANTS.md` — upload limits and env knobs (`SOUNDDECK_MAX_UPLOAD_BYTES`, `SOUNDDECK_VERSION`, `MIN_UPLOAD_FREE_BYTES`, `ALLOWED_EXTENSIONS`)
- `docs/HANDOFF.md` — current status, history, **§6 known issues and open races** (read before touching delete/restart/pump logic), backlog
- `README.md` — run/Docker/GHCR details; `.env.example` — all env vars

## Code style

Python 3.10+, `from __future__ import annotations` in every module.

**Bilingual comments: English first, then a `RU:` line** — the convention in all docstrings and non-trivial comments:

```python
def clamp_target_lufs(value: float) -> float:
    """Clamp target LUFS to -50..0.
    RU: Ограничивает целевой LUFS диапазоном -50..0.
    """
```

- User-facing API `error` strings are **Russian** (UI toasts show them verbatim); keep a short EN equivalent in a comment when adding copy (see `INSUFFICIENT_DISK_ERROR_RU` in `app.py`).
- Ruff rules are deliberately pinned to `E4, E7, E9, F` in `pyproject.toml`. Do **not** widen the rule set as a side effect of other work.
- `davey>=0.1.7,<0.2` is a hard pin: davey 0.2.0 with discord.py 2.7.1 plays **silent** voice. Never upgrade it (upstream issue #10548).

## Testing

- The suite is hermetic: temp dirs + SQLite, `discord.Client` mocked (`conftest.py`), no network, no token, no FFmpeg. New tests must stay hermetic — reuse fixtures `flask_client`, `sound_manager`, `wav_file_storage`, `tmp_library`.
- Changes ship with tests. `uv run pytest -q` green (10 s per-test timeout) + `uv run ruff check .` clean is the definition of done.
- Never delete or skip a failing test to get green.

## Boundaries

- Never: commit `.env`, secrets, or anything under `data/`; upgrade `davey` to 0.2; add auth (v1 trust boundary is the bind address — `FLASK_HOST=127.0.0.1`); widen ruff rules; touch `uv.lock` by hand (use `uv add` / `uv lock`).
- Ask first: new dependencies, changes to the REST API shape, `Dockerfile` / CI changes.
- In-memory queue and nowPlaying clear on every restart — that is intended, not a bug to fix.

## Git workflow

- Branch: `<tool>/<short-task-name>` (e.g. `cursor/fix-queue-limit`).
- Commit: imperative, append the SOU ticket when applicable: `Fix queue limit (SOU-64)`.
- PR → `main`. CI (`.github/workflows/docker-publish.yml`) only builds/pushes the Docker image to GHCR on `main` pushes and `v*` tags — there is **no test CI**, so local pytest is the quality gate. Do not push `v*` tags without an explicit release decision (tag name = GHCR image tag).
- **AI disclosure (required):** when an AI agent authors or co-authors commits/PR, it must declare authorship and its exact model in the PR description, e.g.:

  ```
  AI disclosure: written by <agent/tool name>, model <exact model name/ID>.
  ```

  Prefer the standard commit trailer as well: `Co-Authored-By: <agent> (<exact model>) <agent-email-or-empty@local>`.
- **Preserve AI disclosure when rewriting history:** `git rebase` / `git rebase -i` (squash, reword), `git reset` + recommit, and `git commit --amend` must keep the `Co-Authored-By` trailer (and the PR description disclosure) intact — never drop it when squashing or rewording commits.
- **UI screenshot (required):** when a pull request changes the UI (`templates/`, CSS, or anything a user sees), include a screenshot of the change or the feature. Capture the live app at http://127.0.0.1:5000 and put the image in the PR. If the app cannot be started, say so in the PR instead of a fake screenshot. How to capture it: `.cursor/skills/ui-proof-to-library/SKILL.md`.
- **PR link (required):** an agent that opens a pull request immediately gives the user the link to that PR.
