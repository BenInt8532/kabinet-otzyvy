"""Метка в шапке карточки - те же слова, что в списках:
закрыто кнопкой - «Закрыто без ответа»; закрыто ответом с площадки - «Ответ на площадке» (и в «Что сделать»); короткий
опубликован - «Ждёт полного ответа»; своя задача управляющего - «У управляющего»."""
from __future__ import annotations

from datetime import datetime

from kabinet import marshruty_kartochka as mk
from kabinet import obshchee, otvety_ploshchadki

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)


def _r(**pole):
    r = {"status": "otkryta", "zakryl": None, "komu": "administrator", "pomoshch_seychas": 0, "srok": None,
         "srok_polnyj": None, "srok_upr": None, "staryj": 0, "korotkij_opublikovan_kogda": None}
    r.update(pole)
    return r


def _tekst(r):
    m = mk.metka_srochnosti(r, SEJCHAS)
    return m["tekst"] if m else None


def test_m1_zakryto_bez_otveta():
    assert _tekst(_r(status="otvechena", zakryl=obshchee.ZAKRYL_NE_NUZHEN)) == "Закрыто без ответа"


def test_m2_otvet_na_ploshchadke():
    assert _tekst(_r(status="otvechena", zakryl=otvety_ploshchadki.ZAKRYL)) == "Ответ на площадке"


def test_otvecheno_iz_kabineta_kak_bylo():
    assert _tekst(_r(status="otvechena", zakryl="администратор")) == "Отвечено"


def test_m3_zhdet_polnogo():
    assert _tekst(_r(status="korotkij_opublikovan")) == "Ждёт полного ответа"


def test_m4_svoya_zadacha_upravlyayushchego():
    assert _tekst(_r(komu="upravlyayushchij")) == "У управляющего"


def test_peredana_kak_bylo():
    assert _tekst(_r(status="peredana", komu="upravlyayushchij")) == "У управляющего"


def test_obychnaya_otkrytaya_bez_metki():
    assert _tekst(_r()) is None


# ---------- М5: пометки о пациенте; М7: «Ответ на площадке» у отвеченных в кабинете (администратор) ----------

import json
import re

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, dobavit_zadachu, vojti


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


def test_m5_srochnaya_v_chto_sdelat_ostalnye_ne_pokazany(kl, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], pomoshch_seychas=1, srok="2026-12-10T23:59:00+05:00",
                          pometki='["нужна срочная помощь — связаться сегодня", "просит связаться", "ушёл к другим"]',
                          tekst="ПОМЕТКИ")
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303
    t = kl.get(f"/otzyv/{oid}").text
    chto_sdelat = re.search(r'<div class="blok goal">(.*?)</div>\s*</div>', t, re.S).group(1)
    assert "Нужна срочная помощь — связаться сегодня" in chto_sdelat
    assert t.count("связаться сегодня") == 1                      # в рекомендациях не повторяется
    assert "просит связаться" not in t.lower() and "ушёл к другим" not in t.lower()


def test_m7_admin_otvechen_v_kabinete_bez_otveta_na_ploshchadke(kl, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], status="otvechena", zakryl="администратор", data="2026-12-05",
                          pl_data="2026-12-06", pl_tekst="Спасибо", zakryto="2026-12-06T10:00:00+05:00",
                          opublikovano_kogda="2026-12-06T10:00:00+05:00", tekst="ОТВЕЧЕН-В-КАБИНЕТЕ")
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303
    t = kl.get("/otzyvy?period=vse").text
    stroka = re.search(rf'href="/otzyv/{oid}"(.*?)</a>', t, re.S).group(1)
    assert "Отвечено" in stroka and "Ответ на площадке" not in stroka
