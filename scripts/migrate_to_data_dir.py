#!/usr/bin/env python3
"""Migrate legacy root uploads/backgrounds/DB into data/ (SOU-47).

RU: Переносит старые корневые uploads/backgrounds/БД в data/ (SOU-47).

Default destinations (override with SOUNDDECK_* if set when running the app later):
  uploads/       → data/uploads/
  backgrounds/   → data/backgrounds/   (skips tracked README/.gitkeep conflicts carefully)
  sounddeck.db*  → data/sounddeck.db*

Usage / Использование:
  python scripts/migrate_to_data_dir.py           # apply
  python scripts/migrate_to_data_dir.py --dry-run # report only
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
LEGACY_UPLOADS = ROOT / "uploads"
LEGACY_BACKGROUNDS = ROOT / "backgrounds"
LEGACY_DB = ROOT / "sounddeck.db"
DEST_UPLOADS = DATA / "uploads"
DEST_BACKGROUNDS = DATA / "backgrounds"
DEST_DB = DATA / "sounddeck.db"
# Placeholders that stay in git — do not treat as user media to move.
# RU: Плейсхолдеры в git — не считать пользовательскими файлами для переноса.
_SKIP_NAMES = frozenset({".gitkeep", "README.md"})


def _iter_user_files(directory: Path) -> list[Path]:
    """List non-placeholder files/dirs directly under ``directory``.
    RU: Список файлов/каталогов без плейсхолдеров прямо в ``directory``.
    """
    if not directory.is_dir():
        return []
    return sorted(
        (p for p in directory.iterdir() if p.name not in _SKIP_NAMES),
        key=lambda p: p.name.casefold(),
    )


def _move_path(src: Path, dest: Path, *, dry_run: bool) -> str:
    """Move ``src`` to ``dest`` if dest is free; return a status line.
    RU: Переносит ``src`` в ``dest``, если место свободно; возвращает строку статуса.
    """
    if dest.exists():
        return f"SKIP  {src.relative_to(ROOT)} → {dest.relative_to(ROOT)} (destination exists)"
    if dry_run:
        return f"MOVE  {src.relative_to(ROOT)} → {dest.relative_to(ROOT)} (dry-run)"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    return f"MOVED {src.relative_to(ROOT)} → {dest.relative_to(ROOT)}"


def migrate(*, dry_run: bool = False) -> list[str]:
    """Perform (or preview) the root → data/ migration; return log lines.
    RU: Выполняет (или показывает) миграцию корень → data/; возвращает строки лога.
    """
    lines: list[str] = []
    if not dry_run:
        DEST_UPLOADS.mkdir(parents=True, exist_ok=True)
        DEST_BACKGROUNDS.mkdir(parents=True, exist_ok=True)

    for src in _iter_user_files(LEGACY_UPLOADS):
        lines.append(_move_path(src, DEST_UPLOADS / src.name, dry_run=dry_run))

    for src in _iter_user_files(LEGACY_BACKGROUNDS):
        lines.append(_move_path(src, DEST_BACKGROUNDS / src.name, dry_run=dry_run))

    # SQLite main file + WAL/SHM sidecars if present.
    # RU: Основной файл SQLite + WAL/SHM, если есть.
    for suffix in ("", "-wal", "-shm", "-journal"):
        src = Path(str(LEGACY_DB) + suffix) if suffix else LEGACY_DB
        if not src.is_file():
            continue
        dest = Path(str(DEST_DB) + suffix) if suffix else DEST_DB
        lines.append(_move_path(src, dest, dry_run=dry_run))

    if not lines:
        lines.append(
            "OK    nothing to migrate "
            "(no legacy uploads/, backgrounds/ media, or sounddeck.db at repo root)"
        )
    return lines


def main(argv: list[str] | None = None) -> int:
    """CLI entry: parse --dry-run, run migrate, print bilingual summary.
    RU: CLI: разбор --dry-run, migrate, двуязычное резюме.
    """
    parser = argparse.ArgumentParser(
        description="Move legacy SoundDeck root data into data/ (SOU-47)."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned moves without changing the filesystem / только показать план",
    )
    args = parser.parse_args(argv)
    print(f"SoundDeck data migration (repo={ROOT})")
    print("EN: Moving root uploads/, backgrounds/, sounddeck.db* → data/ …")
    print("RU: Перенос корневых uploads/, backgrounds/, sounddeck.db* → data/ …")
    for line in migrate(dry_run=args.dry_run):
        print(line)
    if args.dry_run:
        print("Dry-run only — re-run without --dry-run to apply.")
        print("Только план — запустите без --dry-run, чтобы применить.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
