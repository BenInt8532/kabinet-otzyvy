"""Общие помощники тестов плана 02-03 (цифры и списки управляющего).

novaya_baza(tmp_path) - пустая база с двумя клиниками (id 1 «a», id 2 «b»), без запуска приложения:
числа в ней считаются только по строкам, которые добавил тест.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime

from conftest import dobavit_zadachu
from kabinet import baza as modul_bazy
from kabinet import obshchee

SEGODNYA_TEKST = "2026-12-10"
SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)


def novaya_baza(tmp_path, imya="svodka.db"):
    put = tmp_path / imya
    with closing(sqlite3.connect(str(put))) as conn, conn:
        modul_bazy.sozdat_shemu(conn)
        for i, kod in ((1, "a"), (2, "b")):
            conn.execute("INSERT INTO kliniki (id, kod, nazvanie, podpis) VALUES (?, ?, ?, ?)",
                         (i, kod, f"Клиника {kod.upper()}", f"Команда {kod}"))
    return put


@contextmanager
def soedinenie(put):
    conn = sqlite3.connect(str(put))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def syroe(flagi=None, sut=None) -> str:
    razbor = {}
    if flagi is not None:
        razbor["flagi"] = flagi
    if sut is not None:
        razbor["predlozhenie_sut"] = sut
    return json.dumps({"razbor": razbor}, ensure_ascii=False)


def otzyv(baza, data, put="плохой", zvezd=None, temy=None, nazvaniya=None, **polya):
    """Добавляет отзыв со всеми связанными записями; put «хороший…» ставит 5 звёзд, иначе 2, если zvezd не задан."""
    if zvezd is None:
        zvezd = 5 if put.startswith("хороший") else 2
    if isinstance(temy, list):       # список - превращаем в JSON; строка уходит в базу как есть (для проверки битых данных)
        polya["temy"] = json.dumps(temy, ensure_ascii=False)
        polya["temy_nazvaniya"] = json.dumps(nazvaniya if nazvaniya is not None else temy, ensure_ascii=False)
    elif temy is not None:
        polya["temy"] = temy
    return dobavit_zadachu(baza, data=data, put=put, zvezd=zvezd, **polya)
