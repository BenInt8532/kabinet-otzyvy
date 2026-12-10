"""«Автор повысил оценку» -
только если отзыв стал 4-5★. Счётчик «Повысили оценку после ответа» и подсказка «Достаточно короткого спасибо.» 1★ ->
2-3★ повышением не считают (это «Автор изменил отзыв»)."""
from __future__ import annotations

from datetime import datetime

import pytest

from conftest import PAROL_ADMIN, dobavit_zadachu, vojti
from kabinet import izmeneniya, obshchee

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)


@pytest.fixture(autouse=True)
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


def izmenennyj(baza, bylo, stalo, tekst):
    return dobavit_zadachu(baza, data="2026-12-01", zvezd=stalo, tekst=tekst, bylo_zvezd=bylo, bylo_tekst="Плохо",
                           bylo_data="2026-12-01", pl_izmenen="2026-12-08", pl_data="2026-12-02", pl_tekst="Ответ клиники")


def test_01_schetchik_tolko_stavshie_4_5(klient, okruzhenie):
    baza = okruzhenie["baza"]
    do_3 = izmenennyj(baza, 1, 3, "Стало чуть лучше")
    do_4 = izmenennyj(baza, 2, 4, "Исправили, спасибо")
    do_5 = izmenennyj(baza, 1, 5, "Всё отлично теперь")
    with obshchee.soedinenie(baza) as conn:
        ids = [s["otzyv_id"] for s in izmeneniya.za_period(conn, 1, "2026-12-01", "2026-12-10", SEJCHAS)["povysili"]]
    assert sorted(ids) == sorted([do_4, do_5]) and do_3 not in ids


def test_02_podskazka_spasibo_tolko_stavshim_4_5(klient, okruzhenie):
    baza = okruzhenie["baza"]
    do_3 = izmenennyj(baza, 1, 3, "Стало чуть лучше")
    do_5 = izmenennyj(baza, 1, 5, "Всё отлично теперь")
    vojti(klient, 1, "администратор", PAROL_ADMIN)
    assert izmeneniya.TEKST_SPASIBO in klient.get(f"/otzyv/{do_5}").text
    karta = klient.get(f"/otzyv/{do_3}").text
    # в карточке - «Автор изменил отзыв · 1★ → 3★» зелёной
    assert izmeneniya.TEKST_SPASIBO not in karta and 's1-zel metka-snova' in karta and "Автор изменил отзыв · 1★ → 3★" in karta
