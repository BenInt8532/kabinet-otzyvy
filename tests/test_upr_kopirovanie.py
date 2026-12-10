"""План 02-02, задача 3: «Скопировать» у каждого готового ответа на панели (разметка; буфер обмена проверяет человек)."""
from __future__ import annotations

import html
import re
from datetime import datetime

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import obshchee

KLINIKA_A = 1
SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)


@pytest.fixture
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


def konteynery(t):
    """Содержимое каждого <div data-otvet> панели (до кнопки «Открыть карточку» включительно)."""
    return re.findall(r"<div data-otvet>(.*?)</div>", t, re.S)


def test_01_tri_opasnyh_tri_kontejnera_so_svoim_otvetom(klient, okruzhenie, vremya):
    """На экране готовых ответов и кнопок «Скопировать» нет, у каждого опасного они в его карточке."""
    baza = okruzhenie["baza"]
    ids = [dobavit_zadachu(baza, komu="upravlyayushchij", tekst=f"Опасный КОП{n}", otvet=f"Свой ответ ОТВ{n}") for n in (1, 2, 3)]
    assert vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303
    t = klient.get("/upravlyayushchij").text
    assert "data-kopirovat" not in t and "data-otvet" not in t
    for n, oid in enumerate(ids, 1):
        k = klient.get(f"/otzyv/{oid}").text
        assert len(re.findall(r"<textarea[^>]*data-chernovik", k)) == 1
        assert k.count("data-kopirovat") == 1
        assert re.search(rf"<textarea[^>]*>\s*Свой ответ ОТВ{n}</textarea>", k)             # у каждого - свой текст


def test_02_peredannomu_administratoru_knopki_net(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный на передачу КОП", otvet="Ответ КОП-ПЕРЕД")
    assert vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303
    assert "data-kopirovat" not in klient.get("/upravlyayushchij").text
    klient.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "Причина"})
    posle = klient.get("/upravlyayushchij").text
    assert "data-kopirovat" not in posle and "Ответ КОП-ПЕРЕД" not in posle


def test_03_kartochka_upravlyayushchego_odna_knopka_administratora_kak_v_faze_1(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный для карточки", otvet="Ответ карточки КАР")
    obychnyj = dobavit_zadachu(baza, tekst="Обычная для карточки", otvet="Ответ обычной ОБЫЧ")
    assert vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303
    t = klient.get(f"/otzyv/{oid}").text
    assert t.count("data-kopirovat") == 1 and "data-otvet" not in t                         # карточка: поле одно, JS берёт первое на странице
    assert "Ответ карточки КАР" in html.unescape(t)
    assert vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303
    t = klient.get(f"/otzyv/{obychnyj}").text
    assert "data-kopirovat" in t and "data-izmenit" in t and ">Скопировать<" in t and ">Изменить<" in t


def test_04_skript_ishchet_svoj_kontejner(klient):
    r = klient.get("/static/kabinet.js")
    assert r.status_code == 200
    assert "closest" in r.text and "data-otvet" in r.text and "data-chernovik" in r.text
    assert "data-izmenit" in r.text                                                          # правка в карточке не потеряна
