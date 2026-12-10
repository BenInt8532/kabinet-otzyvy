"""Карточка и списки: подсказки, только-просмотр, шапка на телефоне, строка списка.

Подсказка с кнопками должна совпадать - подсказка «обратился: да/нет» словами кнопок «вышел на
    связь»; только при показе, база не меняется.
Отзыв, переданный администратором управляющему, у администратора - с надписью «Отзыв ведёт управляющий — только
просмотр». Ссылка на главную не нужна; ссылок «← назад» нет, на узком экране шапка закреплена.
Строка «Все отзывы» на телефоне открывает карточку, галочку не ставит (kabinet.js).
В строке списка только суть; без сути - «тема: первые слова»
    по целому слову; верхнее поле «sut» записи цепочки идёт в razbor.sut_kratko при импорте.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import importer, metki, nastrojki, obshchee
from kabinet.marshruty_kartochka import podskazka_svyazi

SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
PODSKAZKA_CEPOCHKI = "если пациент обратится — довести до решения; отметить «обратился: да/нет, чем закончилось»"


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


def _adm(kl):
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303


def _upr(kl):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303



def test_p2_podskazka_slovami_knopok():
    assert podskazka_svyazi(PODSKAZKA_CEPOCHKI) == \
        ("если пациент выйдет на связь — довести до решения; включить «Пациент вышел на связь» и записать, чем "
         "закончилось")          # вместо кнопок «да / нет» - переключатель
    assert podskazka_svyazi("Пациентка обратилась. Обратиться можно") == "Пациентка вышла на связь. Выйти на связь можно"
    assert podskazka_svyazi("обращение принято") == "обращение принято"            # другие слова не трогаются


def test_p2_kartochka_i_baza(kl, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], zadacha_obratilsya=PODSKAZKA_CEPOCHKI)
    _adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    assert "включить «Пациент вышел на связь» и записать, чем закончилось" in t and "да/нет" not in t
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:            # база не меняется
        assert conn.execute("SELECT zadacha_obratilsya FROM razbor WHERE otzyv_id = ?", (oid,)).fetchone()[0] == \
            PODSKAZKA_CEPOCHKI



NADPIS = "Отзыв ведёт управляющий — только просмотр"


def test_p3_peredan_upravlyayushchemu_tolko_prosmotr(kl, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    _adm(kl)
    assert NADPIS not in kl.get(f"/otzyv/{oid}").text                          # своя открытая задача - не надпись
    r = kl.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "Посмотрите, пожалуйста"})
    assert r.status_code in (303, 302)
    t = kl.get(f"/otzyv/{oid}").text
    assert NADPIS in t and f'action="/otzyv/{oid}/opublikoval"' not in t
    # задача управляющего по маршруту (komu = upravlyayushchij) - тоже, как было
    oid2 = dobavit_zadachu(okruzhenie["baza"], komu="upravlyayushchij")
    assert NADPIS in kl.get(f"/otzyv/{oid2}").text



def test_p3a_net_ssylok_nazad(kl, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    _adm(kl)
    for adres in ("/spisok", "/spisok/vse", "/otzyvy", "/otvechennye", f"/otzyv/{oid}"):
        t = kl.get(adres).text
        assert "← На главную" not in t and "← К отзывам клиники" not in t and 'class="nazad"' not in t, adres
    kl.post("/vyhod")
    _upr(kl)
    for adres in ("/upravlyayushchij", "/upravlyayushchij/vse", "/otvechennye",
                  "/upravlyayushchij/otzyvy?tema=ochered&vid=zhaloby", f"/otzyv/{oid}"):
        t = kl.get(adres).text
        assert "← На главную" not in t and 'class="nazad"' not in t, adres


def test_p3a_shapka_zakreplena_tolko_na_uzkom_ekrane():
    css = (nastrojki.KOREN / "kabinet" / "static" / "stil.css").read_text(encoding="utf-8")
    blok = css[css.index("на узком экране шапка с меню"):]
    uzkij = blok[blok.index("@media (max-width: 820px)"):]
    assert ".polosa { position: sticky; top: 0;" in uzkij
    # на компьютере (правило вне @media) шапка не закреплена
    obshchee = css[css.index(".polosa {"):css.index("}", css.index(".polosa {"))]
    assert "sticky" not in obshchee and "fixed" not in obshchee
    js = (nastrojki.KOREN / "kabinet" / "static" / "kabinet.js").read_text(encoding="utf-8")
    assert "--vysota-shapki" in js



def test_p5_zamenen_v4_stroka_otkryvaet_kartochku():
    """Строка на телефоне не ставит галочку - открывает карточку."""
    js = (nastrojki.KOREN / "kabinet" / "static" / "kabinet.js").read_text(encoding="utf-8")
    assert "UZKIJ_EKRAN" not in js and 'closest(".stroka-s-galochkoj")' not in js
    assert js.count("otmetitGalochku(galochka, sobytie.shiftKey)") == 1          # только щелчок по самой галочке



def test_p7_v_stroke_tolko_sut():
    assert metki.pro_chto("Очередь", "Долго ждал приёма", "Долгое ожидание приёма") == "Долгое ожидание приёма"
    dlinnyj = "Пришёл на приём вовремя, но ждал почти два часа в коридоре, администратор ничего не объяснила и нагрубила"
    s = metki.pro_chto("Очередь", dlinnyj, None)
    assert s.startswith("Очередь: Пришёл на приём") and s.endswith("…")
    nachalo = s[len("Очередь: "):-1]
    assert dlinnyj.startswith(nachalo) and dlinnyj[len(nachalo)] == " "          # обрезано по целому слову
    assert metki.pro_chto("", "Коротко", None) == "Коротко"


def test_p7_sut_iz_zapisi_cepochki():
    pol = importer._polya_razbora({"put": "плохой", "tekst": "x", "sut": "  Долгое   ожидание "}, {})
    assert pol["sut_kratko"] == "Долгое ожидание"
    assert "sut_kratko" not in importer._polya_razbora({"put": "плохой", "tekst": "x"}, {})   # нет поля - не трогаем
