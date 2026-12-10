"""Новый отзыв того же автора - ОТДЕЛЬНЫЙ отзыв, «было -> стало» - только правка того же отзыва.

Автор узнаётся по номеру автора площадки (otzyvy.avtor_id), не по имени. Запись с пометкой «изменён» связывается с
отзывом базы, только если тот не стоит в том же сборе своей
строкой; в карточке нового отзыва - пометка «У автора есть прошлый отзыв об этой клинике» со ссылкой на прошлый.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date

from conftest import dobavit_zadachu
from kabinet import sbor_novyh
from test_otvety_ploshchadki import (  # noqa: F401  (фикстуры и помощники того же набора)
    baza_s_klinikami, chislo, klient_pl, vhod, zadacha, zagruzit_v, zapis)
from test_pisal_snova import (  # noqa: F401
    NOVYJ_TEKST, POLYA_IZM, STARYJ_TEKST, avtor_zapis, otzyv, pole, prezhnij, vremya, zagr)

PROSHLYJ = "У автора есть прошлый отзыв об этой клинике"


def _stroka_sbora(**kw) -> dict:
    """Строка таблицы сбора (sbor_novyh): 2ГИС, Иван Петров."""
    s = {"ploshchadka": "2ГИС", "автор": "Иван Петров", "avtor_id": "u-ivan", "дата": "2026-12-05", "звёзд": "5", "tekst": NOVYJ_TEKST,
         "изменён": "1"}
    s.update(kw)
    return s


# ---------- (1) правка того же отзыва - «было -> стало», как раньше ----------

def test_01_pravka_togo_zhe_otzyva_bylo_stalo(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    a = prezhnij(baza)
    itog = zagruzit_v(okruzhenie, [avtor_zapis()], POLYA_IZM)          # в сборе только изменённая версия
    assert itog["kliniki"]["a"]["izmeneno"] == 1 and chislo(baza, "SELECT COUNT(*) FROM otzyvy") == 1
    assert otzyv(baza, a) == ("2026-11-10", 5, NOVYJ_TEKST) and pole(baza, a, "bylo_zvezd") == 2
    # шаг 3 сбора: строка - правка отзыва базы, не новый отзыв
    assert sbor_novyh.izmeneniya_v_baze(baza, "a", [_stroka_sbora()]) == {0}
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{a}").text
    assert "Автор изменил отзыв" in t and PROSHLYJ not in t and "Автор написал новый отзыв" not in t


# ---------- (2) новый отзыв того же автора - отдельная задача, пометка и ссылка ----------

def test_02_2gis_novyj_otzyv_avtora_ne_skleivaetsya(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    a = prezhnij(baza)
    # в сборе прежний отзыв стоит своей строкой (жив), а рядом - другой отзыв автора с пометкой «изменён»
    zhivoj_a = avtor_zapis(дата="2026-11-10", звёзд="2", текст=STARYJ_TEKST, изменён="0", дата_ответа="2026-11-11")
    # изменённая запись - первой: до правки прежний отзыв ещё не был «занят» своей строкой и склеивался с ней
    itog = zagruzit_v(okruzhenie, [avtor_zapis(), zhivoj_a], POLYA_IZM)
    assert itog["kliniki"]["a"]["izmeneno"] == 0
    assert otzyv(baza, a) == ("2026-11-10", 2, STARYJ_TEKST) and pole(baza, a, "bylo_zvezd") is None
    assert chislo(baza, "SELECT COUNT(*) FROM istoriya_otzyva") == 0
    # шаг 3 сбора: изменённая запись того же автора - новый отзыв (не правка), раз прежний жив в сборе
    stroki = [_stroka_sbora(дата="2026-11-10", звёзд="2", tekst=STARYJ_TEKST, изменён="0"), _stroka_sbora()]
    assert sbor_novyh.izmeneniya_v_baze(baza, "a", stroki) == set()
    novye = sbor_novyh.otobrat_novye(stroki, sbor_novyh.otzyvy_bazy(baza, "a"), date(2026, 12, 10))
    assert [s["дата"] for s in novye] == ["2026-12-05"]
    # импорт заводит его отдельной строкой и задачей по обычным правилам
    b = dobavit_zadachu(baza, avtor="Иван Петров", avtor_id="u-ivan", data="2026-12-05", zvezd=5, tekst=NOVYJ_TEKST, staryj=0, novyj=1,
                        put="хороший")
    assert chislo(baza, "SELECT COUNT(*) FROM zadachi") == 2 and zadacha(baza, a)["status"] == "otvechena"
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{b}").text
    assert PROSHLYJ in t and f'href="/otzyv/{a}"' in t and "10.11.2026" in t
    assert "Автор изменил отзыв" not in t
    # новый отзыв того же автора - серая метка шапки «Автор написал новый отзыв» со ссылкой на строку
    assert '<a class="prio s1-ser metka-snova" href="#proshlyj-otzyv" data-otkryt="proshlyj-otzyv">Автор написал новый отзыв</a>' in t
    assert PROSHLYJ not in klient_pl.get(f"/otzyv/{a}").text                 # у первого отзыва автора прошлого нет
    assert "Автор написал новый отзыв" not in klient_pl.get(f"/otzyv/{a}").text


def test_03_yandex_novyj_otzyv_avtora_otdelnyj_s_poometkoj(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    a = dobavit_zadachu(baza, ploshchadka="Яндекс", avtor="Нурлан Садыров", avtor_id="y-1", data="2026-11-13", zvezd=3,
                        tekst="Средне, долго ждал", staryj=0, novyj=1)
    b = dobavit_zadachu(baza, ploshchadka="Яндекс", avtor="нурлан  садыров", avtor_id="y-1", data="2026-11-29", zvezd=1,
                        tekst="Снова пришёл, стало хуже", staryj=0, novyj=1)
    # тот же автор на другой площадке - не «прошлый отзыв» (имена разных площадок не сравниваем)
    c = dobavit_zadachu(baza, ploshchadka="2ГИС", avtor="Нурлан Садыров", avtor_id="y-1", data="2026-12-01", zvezd=2,
                        tekst="Отзыв на 2ГИС", staryj=0, novyj=1)
    assert chislo(baza, "SELECT COUNT(*) FROM zadachi") == 3
    assert pole(baza, b, "bylo_zvezd") is None and otzyv(baza, a)[1] == 3
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{b}").text
    assert PROSHLYJ in t and f'href="/otzyv/{a}"' in t and "Автор изменил отзыв" not in t and "Автор написал новый отзыв" in t
    assert PROSHLYJ not in klient_pl.get(f"/otzyv/{a}").text
    assert PROSHLYJ not in klient_pl.get(f"/otzyv/{c}").text


def test_04_zagruzka_otvetov_ne_skleivaet_s_otzyvom_opublikovannym_posle_pravki(baza_s_klinikami, tmp_path):
    """Отзыв базы, опубликованный позже даты правки, её прежней версией быть не может."""
    a = prezhnij(baza_s_klinikami, data="2026-12-07")
    itog = zagr(baza_s_klinikami, tmp_path, [avtor_zapis()])               # правка 05.12, отзыв в базе от 07.12
    assert itog["kliniki"]["a"]["izmeneno"] == 0 and otzyv(baza_s_klinikami, a)[1] == 2
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn:
        assert conn.execute("SELECT COUNT(*) FROM istoriya_otzyva").fetchone()[0] == 0


# ---------- (3) автор - по номеру автора площадки, не по имени ----------

def test_05_odno_imya_bez_nomera_ne_proshlyj(klient_pl, okruzhenie):
    """Одно имя («Apple User») без номера автора площадки - разные люди: пометки «прошлый отзыв» нет; с разными номерами -
    тоже нет; с одинаковым номером - есть."""
    baza = okruzhenie["baza"]
    a = dobavit_zadachu(baza, ploshchadka="Яндекс", avtor="Apple User", data="2026-11-01", zvezd=5, tekst="Первый",
                        staryj=0, novyj=1)
    b = dobavit_zadachu(baza, ploshchadka="Яндекс", avtor="Apple User", data="2026-11-20", zvezd=1, tekst="Второй",
                        staryj=0, novyj=1)
    c = dobavit_zadachu(baza, ploshchadka="Яндекс", avtor="Apple User", avtor_id="y-7", data="2026-11-25", zvezd=2,
                        tekst="Третий", staryj=0, novyj=1)
    d = dobavit_zadachu(baza, ploshchadka="Яндекс", avtor="Apple User", avtor_id="y-8", data="2026-11-26", zvezd=2,
                        tekst="Четвёртый", staryj=0, novyj=1)
    e = dobavit_zadachu(baza, ploshchadka="Яндекс", avtor="Apple User", avtor_id="y-7", data="2026-11-28", zvezd=1,
                        tekst="Пятый", staryj=0, novyj=1)
    vhod(klient_pl, "администратор")
    for oid in (b, c, d):
        assert PROSHLYJ not in klient_pl.get(f"/otzyv/{oid}").text
    t = klient_pl.get(f"/otzyv/{e}").text
    assert PROSHLYJ in t and f'href="/otzyv/{c}"' in t and f'href="/otzyv/{a}"' not in t


def test_06_nomer_avtora_iz_tablicy_sbora(klient_pl, okruzhenie):
    """avtory.dopolnit_iz_sbora кладёт номер автора площадки (колонка avtor_id таблицы Яндекса) в otzyvy.avtor_id;
    имя, которое уже есть, не меняет."""
    from kabinet import avtory
    baza = okruzhenie["baza"]
    a = dobavit_zadachu(baza, ploshchadka="Яндекс", avtor="Нурлан", data="2026-11-13", zvezd=3, tekst="Средне, долго ждал",
                        staryj=0, novyj=1)
    stroki = [{"ploshchadka": "Яндекс", "автор": "Нурлан С.", "avtor_id": "abc123", "дата": "2026-11-13", "звёзд": "3",
               "tekst": "Средне, долго ждал"}]
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.row_factory = sqlite3.Row
        avtory.dopolnit_iz_sbora(conn, 1, stroki)
        assert tuple(conn.execute("SELECT avtor, avtor_id FROM otzyvy WHERE id = ?", (a,)).fetchone()) == ("Нурлан", "abc123")
