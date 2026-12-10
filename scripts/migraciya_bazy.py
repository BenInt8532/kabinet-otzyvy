"""Миграция рабочей базы кабинета с копией: сначала копия в tmp/ (с датой в имени), потом схема и данные новой версии.

Запуск: .venv/Scripts/python.exe scripts/migraciya_bazy.py <база> [<база> ...]
Что делает (baza.sozdat_shemu, один раз на базу):
- версия 4: таблица истории версий отзыва (istoriya_otzyva), zadachi.srok_ot, klyuchi_izmenenij;
- версия 5: пересчёт ключей отзывов (площадка, автор, номер одинаковой записи) - id и все связи остаются.
Запускать при остановленном кабинете (служба, автоимпорт): миграция идёт одной транзакцией.
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOREN))

from kabinet import baza, obshchee  # noqa: E402


def main(argv: list[str], papka_kopij: Path | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if not argv:
        print(__doc__)
        return 2
    for b in argv:
        put = Path(b)
        if not put.is_file():                 # опечатка в пути не создаёт пустую базу
            print(f"нет базы: {put}")
            return 2
        conn = sqlite3.connect(f"{put.resolve().as_uri()}?mode=rw", uri=True)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            versiya = conn.execute("PRAGMA user_version").fetchone()[0]
        finally:
            conn.close()
        kopiya = (papka_kopij or KOREN / "tmp") / f"{put.stem}-{datetime.now():%Y-%m-%d-%H%M%S}{put.suffix}"
        kopiya.parent.mkdir(exist_ok=True)
        shutil.copy(put, kopiya)
        print(f"== {put.name}: копия {kopiya}; версия схемы была {versiya}")
        with obshchee.soedinenie(put) as c:
            klyuchi_do = {r[0]: r[1] for r in c.execute("SELECT id, klyuch FROM otzyvy")}
            baza.sozdat_shemu(c)
            klyuchi_posle = {r[0]: r[1] for r in c.execute("SELECT id, klyuch FROM otzyvy")}
            print(f"   версия схемы стала {c.execute('PRAGMA user_version').fetchone()[0]}; отзывов {len(klyuchi_posle)} "
                  f"(было {len(klyuchi_do)}); ключей пересчитано {sum(1 for i in klyuchi_do if klyuchi_do[i] != klyuchi_posle.get(i))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
