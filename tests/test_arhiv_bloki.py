"""Архив «Отвеченные», без кнопки «Отвеченные» на дашборде, «Чего не хватает» - только предложения, «На что жалуются»
свёрнутым списком, кнопка «Просмотреть все отзывы».

Ссылки «Отвеченные» на дашборде нет; «Отвеченные» - архив с выбором дат (когда что было сделано); кнопка называется
«Просмотреть все отзывы».
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, stroki_ids
from kabinet import obshchee

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
SEGODNYA = SEJCHAS.date()


@pytest.fixture
def klient_pustoj(okruzhenie, monkeypatch):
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


def upr(klient):
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303


def adm(klient):
    assert vojti(klient, 1, "администратор", PAROL_ADMIN).status_code == 303


def otvechen(baza, kogda: str, **polya) -> int:
    return dobavit_zadachu(baza, status="otvechena", opublikovano_kogda=kogda, zakryto=kogda, **polya)


def vidimyj(t: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", t))


def ids_arhiva(t: str) -> list[int]:
    # строки архива - общий класс .stroka-upr, как во всех списках
    return [int(i) for i in re.findall(r'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/(\d+)"', t)]


# ---------- кнопки «Отвеченные» на дашборде нет ----------

def test_01_na_dashborde_net_knopki_otvechennye(klient_pustoj):
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert "Отвеченные — все отвеченные отзывы клиники" not in t
    assert '<a class="knopka" href="/otvechennye">' not in t
    assert t.count('href="/otvechennye"') == 0                     # у управляющего «Отвеченных» в шапке нет


# ---------- «Отвеченные» - архив ----------

def test_03_otvechennye_upravlyayushchego_vo_vse_otzyvy(klient_pustoj, okruzhenie):
    """Отдельной страницы «Отвеченные» у управляющего нет (как у администратора): старый адрес ведёт в его «Все отзывы
    клиники»; период (если он есть у «Всех отзывов»), даты и поиск переносятся, «Только мои ответы» не добавляется."""
    baza = okruzhenie["baza"]
    a = otvechen(baza, "2026-12-08T10:15:00+05:00", tekst="Ответил АДМИН", zakryl="администратор", data="2026-12-08")
    u = otvechen(baza, "2026-12-09T11:30:00+05:00", tekst="Ответил УПРАВ", zakryl="управляющий", komu="upravlyayushchij",
                 data="2026-12-09")
    upr(klient_pustoj)
    r = klient_pustoj.get("/otvechennye")
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij/vse"
    for adres, kuda in (("/otvechennye?period=nedelya", "/upravlyayushchij/vse?period=nedelya"),
                        ("/otvechennye?period=vse&q=Петров", "/upravlyayushchij/vse?period=vse&q=%D0%9F%D0%B5%D1%82%D1%80%D0%BE%D0%B2"),
                        ("/otvechennye?s=2026-09-30&po=2026-12-01", "/upravlyayushchij/vse?s=2026-09-30&po=2026-12-01"),
                        ("/otvechennye?period='; DROP TABLE", "/upravlyayushchij/vse")):
        r = klient_pustoj.get(adres)
        assert r.status_code == 303 and r.headers["location"] == kuda, adres
    t = klient_pustoj.get("/otvechennye", follow_redirects=True).text
    assert f'href="/otzyv/{a}"' in t and f'href="/otzyv/{u}"' in t            # отвеченные - во «Все отзывы клиники»
    assert "moi=1" not in t


def test_04_otvechennye_bez_vhoda_na_vhod(klient_pustoj):
    r = klient_pustoj.get("/otvechennye")
    assert r.status_code in (303, 401, 403) and "/upravlyayushchij/vse" not in r.headers.get("location", "")
    assert "/otzyvy" not in r.headers.get("location", "")


def test_05_otvechennye_administratora_vo_vse_otzyvy(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    a = otvechen(baza, "2026-12-08T10:15:00+05:00", tekst="Ответил АДМИН", zakryl="администратор")
    u = otvechen(baza, "2026-12-09T11:30:00+05:00", tekst="Ответил УПРАВ", zakryl="управляющий", komu="upravlyayushchij")
    adm(klient_pustoj)                                              # у администратора - только его задачи
    # у администратора «Отвеченные» - частью «Все отзывы» («Только мои ответы»), старый адрес перенаправляется
    r = klient_pustoj.get("/otvechennye", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/otzyvy?moi=1"
    t = klient_pustoj.get("/otzyvy?moi=1&period=vse").text
    assert f'href="/otzyv/{a}"' in t and f'href="/otzyv/{u}"' not in t and 'href="/spisok"' in t


# ---------- «Чего не хватает пациентам» - только предложения ----------

def test_07_nehvatka_tolko_predlozheniya(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    chist = dobavit_zadachu(baza, tekst="Грязно в туалете", data="2026-12-08", temy='["chistota_osnashchenie"]',
                            temy_nazvaniya='["Чистота, оснащение"]')
    dobavit_zadachu(baza, tekst="Опять грязно", data="2026-11-20", temy='["chistota_osnashchenie"]',
                    temy_nazvaniya='["Чистота, оснащение"]')
    pred = dobavit_zadachu(baza, tekst="Поставьте кулер", put="хороший", zvezd=5, data="2026-12-07", predlozhenie=1,
                           syroe='{"razbor": {"predlozhenie_sut": "Кулер"}}')
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert stroki_ids(t, "nehvatka") == [pred] and schet(t, "nehvatka") == 1
    assert "Чистота, оснащение" not in razdel(t, "nehvatka")
    # тема - в «На что жалуются»
    assert "Чистота, оснащение" in razdel(t, "zhaloby") and 'data-tema="Чистота, оснащение" data-chislo="2"' in t
    assert chist


# ---------- «На что жалуются» - свёрнутый список ----------

def test_08_o_chem_zhaluyutsya_svernuto_s_otzyvami(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    och = [dobavit_zadachu(baza, tekst=f"Очередь у кабинета {i}", data=f"2026-12-0{i + 1}", temy='["ochered"]',
                           temy_nazvaniya='["Очередь"]') for i in range(2)]
    gr = dobavit_zadachu(baza, tekst="Нагрубили на ресепшене", data="2026-12-05", temy='["grubost"]',
                         temy_nazvaniya='["Грубость персонала"]')
    dobavit_zadachu(baza, tekst="Хороший", put="хороший", zvezd=5, data="2026-12-05")
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    # свёрнутый «На что жалуются» заменён таблицей «На что жалуются и почему уходят»;
    # отзывы темы - по числу-ссылке на странице-фильтре
    r = razdel(t, "zhaloby")
    assert 'id="spisok-temy"' not in t
    assert re.search(r'id="spisok-zhaloby">\s*<details>\s*<summary class="spisok-zagolovok', r)   # свёрнут
    assert "<details open" not in r
    assert '<span class="spisok-nazvanie">На что жалуются и почему уходят</span>' in r and schet(t, "zhaloby") == 3
    stroka_och = r[r.index('data-tema="Очередь"'):r.index('data-tema="Грубость персонала"')]
    # вместо метки «повторяется» - колонка «За год» (2 за 12 месяцев, ссылка vid=god)
    assert "vid=zhaloby" in stroka_och and ">2</a>" in stroka_och and "повторяется" not in stroka_och
    assert re.search(r'<td class="za-god"[^>]*><a class="chislo-ssylka" href="[^"]*vid=god[^"]*">2</a>', stroka_och)
    f = klient_pustoj.get("/upravlyayushchij/otzyvy", params={"tema": "ochered", "vid": "zhaloby"}).text
    assert sorted(int(i) for i in re.findall(r'href="/otzyv/(\d+)"', f)) == sorted(och)
    assert klient_pustoj.get(f"/otzyv/{gr}").status_code == 200
    bez_adresov = re.sub(r'href="[^"]*"', "", t)
    assert "grubost" not in bez_adresov and "ochered" not in bez_adresov                  # кодов на экране нет


def test_09_o_chem_zhaluyutsya_pusto_i_kod_temy(klient_pustoj, okruzhenie):
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    # пустое - в таблице и в графике обзора
    assert schet(t, "zhaloby") == 0 and "Жалоб и ушедших за период нет" in razdel(t, "zhaloby")
    assert "Плохих отзывов за период нет" in t
    dobavit_zadachu(okruzhenie["baza"], tekst="Без названия темы", data="2026-12-08", temy='["neizvestnyj_kod"]')
    t = klient_pustoj.get("/upravlyayushchij").text
    assert "neizvestnyj_kod" not in re.sub(r'href="[^"]*"', "", t) and "Тема не определена" in razdel(t, "zhaloby")


# ---------- «Просмотреть все отзывы» ----------

def test_10_knopka_prosmotret_vse_otzyvy(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    for i in range(3):
        dobavit_zadachu(baza, tekst=f"Старый {i}", data=f"2026-11-0{i + 1}", novyj=0, staryj=1)
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    # кнопка-дубль «Посмотреть все отзывы» убрана - «Все отзывы» в меню
    assert "Посмотреть все отзывы" not in t and 'href="/upravlyayushchij/vse"' in t
    assert not re.search(r"Просмотреть все</a>", t)
    adm(klient_pustoj)
    t = klient_pustoj.get("/spisok").text
    assert '<a class="knopka" href="/spisok/vse">Посмотреть все задачи</a>' in t
    assert not re.search(r"Просмотреть все</a>", t)
