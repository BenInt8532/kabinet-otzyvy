"""Исходный текст отзыва в базе кабинета (otzyvy.tekst).

В GigaChat отзыв уходит только обезличенным: цепочка (cepochka/konvejer_a2_v3.py) заменяет имена, телефоны, почту, ссылки
метками ([ИМЯ], [ТЕЛЕФОН] …) и пишет в свою запись обезличенный текст (поле "tekst") и исходный (поле "tekst_ishodnyj").
В базе кабинета хранится исходный текст: импорт берёт "tekst_ishodnyj". У записей прогонов, где этого поля ещё нет,
исходный текст восстанавливается из таблиц сбора отзывов (те же таблицы, что дают имена авторов, kabinet/avtory.py):
строка таблицы с той же датой и звёздами, из которой обезличенный текст получается заменой частей метками. Подходят
несколько разных текстов или ни одного - текст отзыва не меняется.
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

from . import avtory, obshchee

METKI = ("[ИМЯ]", "[ТЕЛЕФОН]", "[ПОЧТА]", "[ССЫЛКА]", "[КАРТА]", "[ИИН]")
_METKA = re.compile("|".join(re.escape(m) for m in METKI))
# служебные хвосты карточки 2ГИС в тексте сбора - цепочка убирает их до обезличивания (METKI_2GIS в konvejer_a2_v3.py)
METKI_2GIS = re.compile(r"\s*\d+\s+посещени\w*|\s*Отзыв подтверждён")


def obezlichen(tekst) -> bool:
    """В тексте есть метка обезличивания - это не исходный текст отзыва."""
    return bool(_METKA.search(str(tekst or "")))


def ochistit(tekst) -> str:
    """Текст строки таблицы сбора в том виде, в каком цепочка его обезличивает: без хвостов 2ГИС, без пробелов по краям;
    хвост Яндекса «… Ещё» срезан, как при загрузке (obshchee.bez_hvosta_eshche)."""
    return obshchee.bez_hvosta_eshche(METKI_2GIS.sub("", str(tekst or "")).strip()).strip()


def podhodit(obezlichennyj, ishodnyj) -> bool:
    """Обезличенный текст получается из исходного заменой частей метками (остальное совпадает знак в знак)."""
    chasti = _METKA.split(str(obezlichennyj or ""))
    if len(chasti) < 2:
        return False
    shablon = "(?:.+?)".join(re.escape(c) for c in chasti)
    return re.fullmatch(shablon, ochistit(ishodnyj), flags=re.S) is not None


def zameny(conn: sqlite3.Connection, klinika_id: int, istochnik: list[dict], demo: bool = False) -> list[dict]:
    """Обезличенные отзывы клиники (demo - демо или свои), у которых нашёлся исходный текст в istochnik
    (строки {data, zvezd, tekst} таблицы сбора). -> [{id, data, bylo, stalo}]; база не меняется."""
    po_dnyu: dict[tuple[str, str], list[str]] = {}
    for r in istochnik:
        po_dnyu.setdefault((str(r.get("data") or "")[:10], str(r.get("zvezd") or "").strip()), []).append(str(r.get("tekst") or ""))
    itog = []
    for oid, data, zvezd, tekst in conn.execute(
            "SELECT id, data, zvezd, tekst FROM otzyvy WHERE klinika_id = ? AND COALESCE(demo, 0) = ? ORDER BY id",
            (klinika_id, 1 if demo else 0)).fetchall():
        if not obezlichen(tekst):
            continue
        kandidaty = {ochistit(t) for t in po_dnyu.get((str(data or "")[:10], str(zvezd if zvezd is not None else "")), [])
                     if podhodit(tekst, t)}
        if len(kandidaty) == 1:
            itog.append({"id": oid, "data": data, "bylo": tekst, "stalo": kandidaty.pop()})
    return itog


def primenit(conn: sqlite3.Connection, klinika_id: int, spisok: list[dict]) -> int:
    """Записывает исходный текст (zameny) в otzyvy.tekst; меняется только всё ещё обезличенный текст. -> сколько строк."""
    n = 0
    for z in spisok:
        cur = conn.execute("UPDATE otzyvy SET tekst = ? WHERE id = ? AND klinika_id = ? AND tekst = ?",
                           (z["stalo"], z["id"], klinika_id, z["bylo"]))
        n += cur.rowcount
    return n


def istochniki(k: dict, koren: Path) -> list[tuple[bool, list[dict]]]:
    """Таблицы сбора клиники k (kliniki.json): свои отзывы - "istochnik_csv"/"nazvanie_v_csv", демо - демо-таблица
    (как у имён авторов, avtory.prostavit). -> [(демо?, строки)]."""
    itog = []
    if k.get("istochnik_csv") and k.get("nazvanie_v_csv"):
        f = avtory._fajl(str(k["istochnik_csv"]), koren)
        if f.is_file():
            itog.append((False, avtory.stroki_kliniki(avtory.chitat_csv(f), str(k["nazvanie_v_csv"]),
                                                      str(k.get("gorod") or ""))))
    demo_f = avtory._demo_csv(koren)
    if demo_f is not None and demo_f.is_file():
        itog.append((True, [r for r in avtory.chitat_csv(demo_f) if r["data"]]))
    return itog


def prostavit(conn: sqlite3.Connection, klinika_id: int, k: dict, koren: Path) -> int:
    """Импорт: обезличенный текст у отзывов клиники заменяется исходным из таблиц сбора (istochniki). Таблицы не читаются
    при KABINET_BEZ_IMEN=1 (тесты, как у имён авторов). -> сколько отзывов исправлено."""
    if os.environ.get("KABINET_BEZ_IMEN"):
        return 0
    return sum(primenit(conn, klinika_id, zameny(conn, klinika_id, stroki, demo)) for demo, stroki in istochniki(k, koren))


def iz_sbora(conn: sqlite3.Connection, klinika_id: int, stroki: list[dict]) -> int:
    """Свой сбор (kabinet/sbor_novyh.py): строки таблиц сбора с «дата», «звёзд», «tekst» -> исходный текст у
    обезличенных отзывов клиники. -> сколько отзывов исправлено."""
    istochnik = [{"data": str(s.get("дата") or "")[:10], "zvezd": str(s.get("звёзд") or "").strip(),
                  "tekst": str(s.get("tekst") or "")} for s in stroki]
    return primenit(conn, klinika_id, zameny(conn, klinika_id, istochnik))
