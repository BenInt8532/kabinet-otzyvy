"""Одна функция состояния отзыва (kabinet/sostoyanie.py): все состояния, порядок проверки, словарь и sqlite3.Row."""
from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest

from kabinet import obshchee, ochered, otvety_ploshchadki
from kabinet import sostoyanie as s

SEJCHAS = datetime(2026, 12, 9, 15, 0, tzinfo=obshchee.TZ)
PROSHEL = "2026-12-01T23:59:59+05:00"
NE_PROSHEL = "2026-12-20T23:59:59+05:00"


def z(**polya) -> dict:
    return {"status": "otkryta", "komu": "administrator", "zakryl": None, "staryj": 0, "srok": NE_PROSHEL,
            "srok_polnyj": None, "srok_upr": None, **polya}


@pytest.mark.parametrize("polya, ozhidaetsya", [
    ({}, s.ZHDET_OTVETA),
    ({"srok": PROSHEL}, s.PROSROCHEN),
    ({"status": "korotkij_opublikovan", "srok_polnyj": NE_PROSHEL}, s.ZHDET_POLNOGO),
    ({"status": "korotkij_opublikovan", "srok_polnyj": PROSHEL}, s.PROSROCHEN),
    ({"status": "peredana"}, s.U_UPRAVLYAYUSHCHEGO),
    ({"status": "peredana", "srok": PROSHEL}, s.U_UPRAVLYAYUSHCHEGO),
    ({"komu": "upravlyayushchij", "srok": None}, s.U_UPRAVLYAYUSHCHEGO),
    # просрочка - только у задачи администратора (ochered.prosrochena)
    ({"komu": "upravlyayushchij", "srok": PROSHEL}, s.U_UPRAVLYAYUSHCHEGO),
    ({"komu": "upravlyayushchij", "status": "korotkij_opublikovan"}, s.ZHDET_POLNOGO),
    ({"status": "otvechena", "zakryl": "администратор"}, s.OTVECHEN),
    ({"status": "otvechena", "zakryl": "управляющий", "srok": PROSHEL}, s.OTVECHEN),
    ({"status": "otvechena", "zakryl": obshchee.ZAKRYL_NE_NUZHEN}, s.ZAKRYT_BEZ_OTVETA),
    ({"status": "otvechena", "zakryl": otvety_ploshchadki.ZAKRYL}, s.OTVET_NA_PLOSHCHADKE),
    # старый отзыв без срока от управляющего не просрочен
    ({"staryj": 1, "srok": PROSHEL}, s.ZHDET_OTVETA),
    ({"staryj": 1, "srok": PROSHEL, "srok_upr": PROSHEL}, s.PROSROCHEN),
])
def test_vse_sostoyaniya(polya, ozhidaetsya):
    assert s.sostoyanie(z(**polya), SEJCHAS) == ozhidaetsya


def test_prosrochen_odno_pravilo_s_ochered():
    for polya in ({}, {"srok": PROSHEL}, {"status": "korotkij_opublikovan", "srok_polnyj": PROSHEL},
                  {"komu": "upravlyayushchij", "srok": PROSHEL}, {"staryj": 1, "srok": PROSHEL}):
        assert (s.sostoyanie(z(**polya), SEJCHAS) == s.PROSROCHEN) == ochered.prosrochena(z(**polya), SEJCHAS)


def test_bez_seychas_prosrochki_net():
    """Без «сейчас» срок не проверяется: просроченная открытая - «ждёт ответа», короткий - «ждёт полного»."""
    assert s.sostoyanie(z(srok=PROSHEL)) == s.ZHDET_OTVETA
    assert s.sostoyanie(z(status="korotkij_opublikovan", srok_polnyj=PROSHEL)) == s.ZHDET_POLNOGO


def test_nepolnye_polya_i_bez_zadachi():
    assert s.sostoyanie({"status": "otvechena"}) == s.OTVECHEN
    assert s.sostoyanie({"status": "korotkij_opublikovan"}) == s.ZHDET_POLNOGO
    assert s.sostoyanie({"status": None}) == s.ZHDET_OTVETA          # отзыв без задачи («Все отзывы», LEFT JOIN)
    assert s.sostoyanie({}) == s.ZHDET_OTVETA


def test_sqlite_row():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    r = conn.execute("SELECT 'otkryta' AS status, 'administrator' AS komu, NULL AS zakryl, 0 AS staryj, "
                     "? AS srok, NULL AS srok_polnyj, NULL AS srok_upr", (PROSHEL,)).fetchone()
    assert s.sostoyanie(r, SEJCHAS) == s.PROSROCHEN
    r2 = conn.execute("SELECT 'otvechena' AS status, ? AS zakryl", (obshchee.ZAKRYL_NE_NUZHEN,)).fetchone()
    assert s.sostoyanie(r2) == s.ZAKRYT_BEZ_OTVETA          # поля komu в выборке нет - не мешает


def test_nabor_sostoyanij():
    assert len(set(s.SOSTOYANIYA)) == 7
    assert set(s.ZAKRYTYE) <= set(s.SOSTOYANIYA)
