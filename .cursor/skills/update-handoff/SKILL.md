---
name: update-handoff
description: >-
  Refresh SoundDeck docs/HANDOFF.md from its last documented tip through the
  latest merged PR on main, then mirror to the Project Library handoff.
  Use when the user says «обнови handoff», «update handoff», «refresh HANDOFF»,
  or asks to sync the handoff after a batch of merges.
---

# Update SoundDeck HANDOFF

## Trigger

User phrases (any language / layout): **«обнови handoff»**, «update handoff», «refresh HANDOFF», «синхронизируй handoff».

## Goal

Bring `docs/HANDOFF.md` on `main` up to date **from the tip already recorded in that file** through the **latest merged PR** (current `main` HEAD). Open **one dedicated docs PR**. Do not mix this refresh into an unrelated feature PR.

## Sources of truth

| Artifact | Path |
| --- | --- |
| Repo handoff (git) | `docs/HANDOFF.md` in `Poshelestim/SoundDeck` |
| Library mirror | `/cursor/stores/bc-627e6392-6a53-4670-94ea-6976341b5de2/docs/sounddeck-handoff.md` |
| Plan / locked decisions | `/cursor/stores/bc-627e6392-6a53-4670-94ea-6976341b5de2/plans/soundboard.plan.md` |
| Preferences | `/cursor/stores/bc-627e6392-6a53-4670-94ea-6976341b5de2/preferences.md` |

Prefer the **local self-hosted worker** checkout `C:\Projects\SoundDeck-1` when it is online; otherwise a cloud worker on the SoundDeck repo.

## Steps

1. **Baseline from HANDOFF**  
   Read `docs/HANDOFF.md` on current `main`. Extract:
   - `main` tip SHA (short + full if present)
   - last listed merged PR number(s) in the header / §7
   - Date line

2. **Delta to HEAD**  
   On `main`:
   - `git fetch origin main && git log --oneline <tip_sha>..origin/main`
   - List **merged** PRs since that tip (GitHub: merged PRs with `mergedAt` after the tip commit, or commits that reference `#N`).  
   Include every landed PR in the window, not only “feature” ones. Skip open/draft PRs unless the user asked to document an in-flight change as **In PR**.

3. **Edit `docs/HANDOFF.md` only** (unless a tiny cross-link in README is required — default: no). Update:
   - Header **Date** (Europe/Moscow)
   - **Merged:** append new PRs with short labels; keep older landmark PRs, trim only if the line is unreadable
   - **`main` tip** SHA + subject + date
   - **§2 Статус** — mark Done / Queued / In PR; fix rows that landed (e.g. Discord chat commands, autoplay, build version)
   - **§3 Файлы** — add/rename key modules only when new files matter
   - **§4 Что поменяли** — one bullet per new PR / coherent change; keep hard-limits / API / deploy notes accurate
   - **§6** — add only *new* failed approaches; do not delete historical lessons
   - **§7** — current tip + next queued steps from tracker/plan (chat commands, voice, auto-join, README, OAuth deferred, etc.)

4. **Mirror to Library**  
   Copy content to `docs/sounddeck-handoff.md` in the Project store. Adjust path wording only:
   - Repo file may say plan/test inventory live in the Cursor Project store
   - Library file may link absolute store paths for plan / test inventory / this mirror  
   Keep technical content identical.

5. **Ship**  
   - Branch from latest `main` (name like `docs/handoff-refresh-YYYYMMDD`)
   - Commit message: `docs: refresh HANDOFF through PR #N` (highest new PR)
   - Open **one** PR titled similarly; body lists PRs covered
   - Do **not** touch HANDOFF in parallel feature PRs while this PR is open

6. **Report**  
   PR URL, tip SHA before → after, list of PRs absorbed, Library mirror path updated.

## Rules

- **Window = last HANDOFF tip → latest merged on `main`.** Do not rewrite history before the tip unless fixing a clear factual error.
- **One HANDOFF PR.** Never open a second concurrent PR that edits `docs/HANDOFF.md`.
- **No secrets** (tokens, real Windows usernames). Prefer `Users\user` anonymization.
- **Tracker:** after merge, coordinator marks related handoff task done; do not invent backlog rows from guesswork.
- If `main` tip already matches HANDOFF tip and there are no newer merges: say so and stop (no empty PR).

## Done when

- PR open (or already up to date with no PR needed)
- Library mirror matches the repo handoff substance
- Report includes PR link + PR numbers covered
