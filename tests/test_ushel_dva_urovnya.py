"""Два уровня «ушёл» в «Кто уходит и почему».

«Ушли к другим» - razbor.ushel; «Под риском ухода» - остальные плохие. Мерила удержания нет (удержание - позже, в CRM
клиник, если их подключать).
"""
from __future__ import annotations

import re
from datetime import datetime

import pytest

from conftest import PAROL_UPRAV, vojti
from ekran_upr import vidimo
from kabinet import obshchee, svodka
from svodka_pomoshch import SEGODNYA_TEKST, novaya_baza, otzyv, soedinenie

SEGODNYA = datetime.fromisoformat(SEGODNYA_TEKST).date()
DALEKO = datetime(2028, 3, 10, 12, 0, tzinfo=obshchee.TZ)


@pytest.fixture
def bd(tmp_path):
    return novaya_baza(tmp_path)


def za(baza, klinika=1):
    with soedinenie(baza) as conn:
        return svodka.za_period(conn, klinika, "mesyac", SEGODNYA)["ushli"]


def ids(spisok):
    return [s["otzyv_id"] for s in spisok]


def test_01_dva_urovnya_za_period(bd):
    ushel = otzyv(bd, "2026-12-09", ushel=1, temy=["ochered"], nazvaniya=["Очередь"])
    risk = otzyv(bd, "2026-12-08", temy=["ochered"], nazvaniya=["Очередь"])
    opasnyj = otzyv(bd, "2026-12-07", put="плохой — ОПАСНЫЙ", komu="upravlyayushchij", temy=["kachestvo"], nazvaniya=["Качество"])
    otzyv(bd, "2026-12-06", put="хороший", zvezd=5)                              # хороший - ни там, ни там
    otzyv(bd, "2026-10-01")                                                      # вне периода
    otzyv(bd, "2026-12-08", klinika_id=2)                                        # чужая клиника
    u = za(bd)
    assert ids(u["otzyvy"]) == [ushel] and u["vsego"] == 1
    assert ids(u["pod_riskom"]["otzyvy"]) == [risk, opasnyj] and u["pod_riskom"]["vsego"] == 2
    assert ushel not in ids(u["pod_riskom"]["otzyvy"])


def test_02_temy_pod_riskom_po_glavnoj_teme(bd):
    for data in ("2026-12-09", "2026-12-08"):
        otzyv(bd, data, temy=["ochered", "zapis"], nazvaniya=["Очередь", "Запись"])
    otzyv(bd, "2026-12-07", temy=["kachestvo"], nazvaniya=["Качество"])
    otzyv(bd, "2026-12-06")                                                      # тем нет
    t = za(bd)["pod_riskom"]["po_temam"]
    assert [(x["nazvanie"], x["chislo"]) for x in t] == [("Очередь", 2), ("Качество", 1), ("Тема не определена", 1)]


def test_03_prezhnie_klyuchi_ne_izmenilis(bd):
    otzyv(bd, "2026-12-09", ushel=1, temy=["ochered"], nazvaniya=["Очередь"])
    otzyv(bd, "2026-12-08", ushel=1, temy=["ochered"], nazvaniya=["Очередь"])
    otzyv(bd, "2026-12-07", ushel=1, temy=["zapis"], nazvaniya=["Запись"])
    otzyv(bd, "2026-12-06")                                                      # под риском - прежних ключей не касается
    u = za(bd)
    assert u["vsego"] == 3
    assert [(x["nazvanie"], x["chislo"]) for x in u["po_temam"]] == [("Очередь", 2), ("Запись", 1)]
    assert len(u["otzyvy"]) == 3 and set(u) == {"vsego", "po_temam", "otzyvy", "pod_riskom"}


def test_04_pusto(bd):
    u = za(bd)
    assert u["pod_riskom"] == {"vsego": 0, "po_temam": [], "otzyvy": []}


# ---------- экран ----------

@pytest.fixture
def ekran(klient, okruzhenie, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: DALEKO)
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303
    return klient, okruzhenie["baza"]


# «Кто уходит и почему» и «На что жалуются» - один блок «На что жалуются и
# почему уходят»: таблица «Тема | Жалоб | Ушли к другим | Могут уйти» (два уровня - столбцы «ушли» и «могут уйти»), под
# ней свёрнутый «Ушли к другим (N)»; отзывы «могут уйти» - на странице-фильтре по числу-ссылке
def razdel(klient) -> str:
    t = klient.get("/upravlyayushchij").text
    nachalo = t.index('id="spisok-zhaloby"')
    return t[nachalo:t.index("</section>", nachalo)]


def stroka_temy(t: str, nazvanie: str) -> str:
    i = t.index(f'<tr data-tema="{nazvanie}">')
    return t[i:t.index("</tr>", i)]


def test_05_ekran_pustoj(ekran):
    klient, _ = ekran
    t = razdel(klient)
    assert "Ушедших за период нет" in t and "Жалоб и ушедших за период нет" in t and "Ушли к другим (0)" in vidimo(t)
    assert "Под риском" not in t and "Отзывы под риском" not in t


def test_06_ekran_dva_urovnya_so_ssylkami(ekran):
    klient, baza = ekran
    a = otzyv(baza, "2028-03-08", ushel=1, tekst="Ушёл к другим врачам", temy=["ochered"], nazvaniya=["Очередь"])
    b = otzyv(baza, "2028-03-07", tekst="Долго ждали в очереди", temy=["ochered"], nazvaniya=["Очередь"], demo=1)
    c = otzyv(baza, "2028-03-06", tekst="Нагрубили", temy=["zapis"], nazvaniya=["<script>alert(1)</script>"])
    otzyv(baza, "2028-03-06", tekst="ЧУЖОЙ ОТЗЫВ", klinika_id=2)
    t = razdel(klient)
    assert "Ушли к другим (1)" in vidimo(t) and "Отзывы под риском" not in t
    och = stroka_temy(t, "Очередь")
    assert re.findall(r'<td class="([\w-]+)"[^>]*>(?:<a [^>]*>)?(\d+)', och) == [
        ("zhalob", "2"), ("za-god", "2"), ("ushli", "1"), ("mogut", "1")]                 # «За год»
    assert "из другой клиники" not in t                               # пометка демо убрана с экрана
    assert "ЧУЖОЙ ОТЗЫВ" not in t
    assert '<tr data-tema="&lt;script&gt;alert(1)&lt;/script&gt;">' in t and "<script>" not in t   # название экранируется
    assert f'href="/otzyv/{a}"' in t                                    # ушедший - строкой под таблицей
    mogut = klient.get("/upravlyayushchij/otzyvy", params={"tema": "ochered", "vid": "mogut", "period": "mesyac"}).text
    assert f'href="/otzyv/{b}"' in mogut and f'href="/otzyv/{a}"' not in mogut
    assert "Очередь: Долго ждали в очереди" in mogut             # строка показывает «Тема: начало текста»
    mogut_c = klient.get("/upravlyayushchij/otzyvy", params={"tema": "zapis", "vid": "mogut"}).text
    assert f'href="/otzyv/{c}"' in mogut_c
