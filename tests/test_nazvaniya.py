"""Названия и числа «Сотрудников».

Названия везде одинаково: гистограмма «На что жалуются (N отзывов)», блок «На что жалуются и почему уходят»;
     старых «О чём жалуются» / «…и кто уходит» нет ни в одной отдаваемой странице обеих ролей (разметка одна на телефон
     и компьютер - отдельных подписей нет).
«Сотрудники»: у частей «Кого хвалят» / «Кого ругают» числа в шапке нет; у человека - «3 жалобы / 1 жалоба /
     5 жалоб», «7 похвал / 1 похвала / 2 похвалы»; серая строка «За выбранный период, больше — выше».
"""
from __future__ import annotations

import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, vidimo
from kabinet import obshchee

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
STARYE = ("О чём жалуются", "о чём жалуются", "кто уходит", "Кто уходит")


@pytest.fixture
def kl(okruzhenie, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)
    pusto = okruzhenie["papka"] / "pusto.jsonl"
    pusto.write_text("", encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    for k in konfig:
        k["istochnik"] = str(pusto)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c


def kto(*imena):
    return json.dumps({"razbor": {"kto": [{"kak_v_otzyve": i, "status": "naiden"} for i in imena]}}, ensure_ascii=False)


def nabor(baza) -> int:
    och = {"temy": '["ochered"]', "temy_nazvaniya": '["Очередь"]'}
    oid = dobavit_zadachu(baza, tekst="Очередь ОДИН", data="2026-12-08", **och)
    dobavit_zadachu(baza, tekst="Ушёл", data="2026-12-07", ushel=1, **och)
    grub = {"kopiya_upr": '["grubost"]', "temy_nazvaniya": '["Грубость персонала"]'}
    for i in range(3):
        dobavit_zadachu(baza, tekst=f"Айгерим {i}", data=f"2026-12-0{i + 1}", syroe=kto("Айгерим"), **grub)
    dobavit_zadachu(baza, tekst="Врач", data="2026-12-04", kopiya_upr='["lechenie"]')
    for i in range(7):
        dobavit_zadachu(baza, put="хороший", zvezd=5, tekst=f"Динара {i}", data=f"2026-12-0{i + 1}",
                        temy_pohvaly='["obshchenie"]', syroe=kto("Динара"))
    dobavit_zadachu(baza, put="хороший", zvezd=5, tekst="Марат", data="2026-12-09", syroe=kto("Марат"))
    return oid


def test_01_staryh_nazvanij_net_nigde(kl, okruzhenie):
    oid = nabor(okruzhenie["baza"])
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303
    stranicy = ["/upravlyayushchij", "/upravlyayushchij?period=kvartal", "/upravlyayushchij?period=god",
                "/upravlyayushchij/vse", "/otvechennye", f"/otzyv/{oid}",
                "/upravlyayushchij/otzyvy?tema=ochered&vid=zhaloby", "/upravlyayushchij/svyaz"]
    for adres in stranicy:
        t = kl.get(adres).text
        for staroe in STARYE:
            assert staroe not in t, (adres, staroe)
    t = kl.get("/upravlyayushchij").text
    assert "<figcaption>На что жалуются (6 отзывов)</figcaption>" in t
    assert '<span class="spisok-nazvanie">На что жалуются и почему уходят</span>' in t
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303
    for adres in ("/spisok", "/spisok/vse", "/otzyvy", "/otvechennye", f"/otzyv/{oid}"):
        t = kl.get(adres).text
        for staroe in STARYE:
            assert staroe not in t, (adres, staroe)


def test_02_sotrudniki_chislo_so_slovom(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303
    t = kl.get("/upravlyayushchij").text
    for kod in ("kogo_hvalyat", "kogo_rugayut"):
        r = razdel(t, kod)
        shapka = re.search(r'<summary class="spisok-zagolovok[^"]*">.*?</summary>', r, re.S).group(0)
        assert 'class="schet' not in shapka, kod                                   # числа в шапке части нет
        assert "больше — выше" not in r, kod                     # порядок виден по числам
    r = vidimo(razdel(t, "kogo_rugayut"))
    vrach = "Врач (имя в отзывах не названо) (1 жалоба)"           # лечение без имени - врач (роль, не имя)
    assert "Айгерим (3 жалобы)" in r and vrach in r
    assert r.index("Айгерим (3 жалобы)") < r.index(vrach)                            # больше - выше
    h = vidimo(razdel(t, "kogo_hvalyat"))
    assert "Динара (7 похвал)" in h and "Марат (1 похвала)" in h


@pytest.mark.parametrize("n, ozhidaem", [(1, "1 жалоба"), (2, "2 жалобы"), (4, "4 жалобы"), (5, "5 жалоб"),
                                         (11, "11 жалоб"), (12, "12 жалоб"), (21, "21 жалоба"), (22, "22 жалобы"),
                                         (0, "0 жалоб")])
def test_03_sklonenie_zhaloby(n, ozhidaem):
    assert obshchee.skolko(n, "жалоба", "жалобы", "жалоб") == ozhidaem


@pytest.mark.parametrize("n, ozhidaem", [(1, "1 похвала"), (2, "2 похвалы"), (7, "7 похвал"), (14, "14 похвал"),
                                         (101, "101 похвала")])
def test_04_sklonenie_pohvaly(n, ozhidaem):
    assert obshchee.skolko(n, "похвала", "похвалы", "похвал") == ozhidaem
