"""Починка текста отзывов, которые импорт положил в базу обезличенными ([ИМЯ], [ТЕЛЕФОН] … вместо исходного текста).

В базе кабинета должен лежать исходный текст отзыва, в GigaChat - только обезличенный (kabinet/ishodnyj_tekst.py).
Скрипт ищет исходный текст в таблицах сбора отзывов: та же дата и звёзды, и обезличенный текст получается из исходного
заменой частей метками; подходят несколько разных текстов или ни одного - отзыв не трогается.

Таблицы сбора:
- "istochnik_csv" / "nazvanie_v_csv" клиники в файле клиник (--kliniki, по умолчанию - файл клиник кабинета);
- таблицы своего сбора: vse-<код>.csv и novye-<код>-*.csv в подпапках --sbor (по умолчанию data\\sbor);
- демо-таблица для демо-отзывов (как у имён авторов, kabinet/avtory.py).

Запуск (из папки kabinet-otzyvy):
  .venv\\Scripts\\python.exe scripts\\pochinit_tekst_otzyvov.py --baza data\\kabinet.db [--kliniki <файл>] [--sbor <папка>]
      - показ: что будет заменено, по отзыву (база не меняется);
  ... --primenit - записать; перед записью рядом с базой - копия <имя>-do-pochinki-ГГГГ-ММ-ДД-ЧЧММ.db.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

KOREN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOREN))
from kabinet import avtory, ishodnyj_tekst, nastrojki  # noqa: E402


def tablicy_sbora(papka: Path, kod: str) -> list[dict]:
    """Строки {data, zvezd, tekst} таблиц своего сбора клиники kod во всех подпапках papka."""
    stroki = []
    if not papka.is_dir():
        return stroki
    for f in sorted(list(papka.rglob(f"vse-{kod}.csv")) + list(papka.rglob(f"novye-{kod}-*.csv"))):
        stroki += [r for r in avtory.chitat_csv(f) if r["data"]]
    return stroki


def najti(conn: sqlite3.Connection, konfig: list[dict], sbor: Path) -> tuple[list[dict], dict[str, int]]:
    """-> (замены [{klinika_id, kod, id, data, demo, bylo, stalo}], сколько обезличенных отзывов в базе по клиникам)."""
    po_kodu = {k.get("kod"): k for k in konfig}
    vse, obezl = [], {}
    for kid, kod in conn.execute("SELECT id, kod FROM kliniki ORDER BY id").fetchall():
        obezl[kod] = sum(1 for (t,) in conn.execute("SELECT tekst FROM otzyvy WHERE klinika_id = ?", (kid,))
                         if ishodnyj_tekst.obezlichen(t))
        if not obezl[kod]:
            continue
        istochniki = ishodnyj_tekst.istochniki(po_kodu.get(kod, {}), nastrojki.poluchit().koren)
        svoi = [s for demo, s in istochniki if not demo]
        svoi = (svoi[0] if svoi else []) + tablicy_sbora(sbor, kod)
        demo = [s for d, s in istochniki if d]
        for d, istochnik in ((False, svoi), (True, demo[0] if demo else [])):
            for z in ishodnyj_tekst.zameny(conn, kid, istochnik, d):
                vse.append({"klinika_id": kid, "kod": kod, "demo": d, **z})
    return vse, obezl


def kopiya_bazy(baza: Path) -> Path:
    """Копия базы рядом (вместе с незаписанным журналом WAL - через backup sqlite)."""
    kuda = baza.with_name(f"{baza.stem}-do-pochinki-{datetime.now():%Y-%m-%d-%H%M}{baza.suffix}")
    with closing(sqlite3.connect(str(baza))) as src, closing(sqlite3.connect(str(kuda))) as dst:
        src.backup(dst)
    return kuda


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = argparse.ArgumentParser(description="Исходный текст отзывов вместо обезличенного")
    a.add_argument("--baza", required=True)
    a.add_argument("--kliniki", help="файл клиник (kliniki.json) с полями istochnik_csv / nazvanie_v_csv")
    a.add_argument("--sbor", default=str(KOREN / "data" / "sbor"), help="папка своего сбора (подпапки с vse-<код>.csv)")
    a.add_argument("--primenit", action="store_true", help="записать (перед записью - копия базы)")
    ar = a.parse_args(argv)
    baza = Path(ar.baza)
    if not baza.is_file():
        print(f"нет базы: {baza}")
        return 1
    put_klinik = Path(ar.kliniki) if ar.kliniki else nastrojki.poluchit().kliniki
    konfig = json.loads(put_klinik.read_text(encoding="utf-8"))
    rezhim = "?mode=ro" if not ar.primenit else ""
    with closing(sqlite3.connect(f"{baza.resolve().as_uri()}{rezhim}", uri=True)) as conn:
        zameny, obezl = najti(conn, konfig, Path(ar.sbor))
    print(f"база: {baza}; файл клиник: {put_klinik}")
    for kod, n in obezl.items():
        naideno = sum(1 for z in zameny if z["kod"] == kod)
        print(f"  {kod}: обезличенных отзывов {n}, исходный текст найден {naideno}, не найден {n - naideno}")
    for z in zameny:
        print(f"\n--- отзыв {z['id']} ({z['kod']}, {z['data']}{', демо' if z['demo'] else ''})")
        print(f"было:   {z['bylo']}")
        print(f"станет: {z['stalo']}")
    if not ar.primenit:
        print(f"\nВсего к замене: {len(zameny)}. Показ - база не менялась; записать: --primenit")
        return 0
    if not zameny:
        print("\nЗаменять нечего - база не менялась")
        return 0
    kopiya = kopiya_bazy(baza)
    print(f"\nкопия базы до починки: {kopiya}")
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        n = sum(ishodnyj_tekst.primenit(conn, kid, [z for z in zameny if z["klinika_id"] == kid])
                for kid in {z["klinika_id"] for z in zameny})
    print(f"заменено: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
