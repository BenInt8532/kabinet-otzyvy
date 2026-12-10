"""Находки проверки в браузере: несохранённая правка и «Опубликовал», подписи плиток, строка модели, заголовок «Ответ»
после ответа, «Сохранено» после «Сохранить итог».

Плитки (б) - в test_dashbord_poryadok.py (test_03, test_04) и test_upr_rabota.py (test_11); строка модели (в) - в
test_zhurnal.py (test_04). Здесь - (а), (г), (д).
"""
from __future__ import annotations

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import nastrojki, obshchee

KLINIKA_A = 1
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
JS = (nastrojki.KOREN / "kabinet" / "static" / "kabinet.js").read_text(encoding="utf-8")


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


def adm(kl):
    assert vojti(kl, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303


def upr(kl):
    assert vojti(kl, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303


def test_a_nesohranennaya_pravka_ostanavlivaet_opublikoval(kl, okruzhenie):
    """(а) Правка не сохранена, нажато «Опубликовал» - отправка останавливается с понятным сообщением (обе роли)."""
    oid = dobavit_zadachu(okruzhenie["baza"], tekst="ПРАВКА")
    for vojti_kak in (adm, upr):
        vojti_kak(kl)
        t = kl.get(f"/otzyv/{oid}").text
        assert 'class="forma-chernovika"' in t and 'class="forma-dejstvie"' in t
        assert ('<p class="preduprezhdenie krasnoe" data-ne-sohraneno role="alert" hidden>Ответ изменён, но не сохранён. '
                'Нажмите «Сохранить», потом «Опубликовал»') in t
    # JS: при открытом для правки поле и изменённом тексте отправку «Опубликовал» останавливает и показывает предупреждение
    for kusok in ('form.forma-chernovika [data-chernovik]', 'pole.value.trim() === pole.defaultValue.trim()',
                  "sobytie.preventDefault();", '[data-ne-sohraneno]', "preduprezhdenie.hidden = false"):
        assert kusok in JS, kusok
    # блокировка кнопки от двойного клика не срабатывает, если отправку остановили
    assert "if (sobytie.defaultPrevented) return;" in JS


def test_g_posle_otveta_zagolovok_otvet(kl, okruzhenie):
    baza = okruzhenie["baza"]
    otkr = dobavit_zadachu(baza, tekst="ОТКРЫТ")
    otv = dobavit_zadachu(baza, tekst="ОТВЕЧЕН", status="otvechena", opublikovano_kogda="2026-11-30T10:00:00+05:00",
                          zakryto="2026-11-30T10:00:00+05:00", zakryl="администратор")
    adm(kl)
    assert 'class="etap-otveta">Черновик ответа</p>' in kl.get(f"/otzyv/{otkr}").text
    t = kl.get(f"/otzyv/{otv}").text
    assert 'class="etap-otveta">Ответ</p>' in t and "Черновик ответа</p>" not in t


def test_d_sohranit_itog_soobshchenie(kl, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], tekst="ИТОГ")
    adm(kl)
    assert "Сохранено" not in kl.get(f"/otzyv/{oid}").text
    r = kl.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "da", "itog": "Позвонили"})
    assert r.status_code == 303 and r.headers["location"] == f"/otzyv/{oid}?sohraneno=itog#obratilsya"
    t = kl.get(r.headers["location"].split("#")[0]).text
    assert '<p class="soobshchenie" role="status">Сохранено</p>' in t
    # блок не сворачивается - «Сохранено» над переключателем
    assert t.index('<section class="svyaz-blok" id="obratilsya">') < t.index("Сохранено</p>") < t.index("data-svyaz")
    assert "Сохранено" not in kl.get(f"/otzyv/{oid}?sohraneno=<b>x</b>").text            # из адреса текст не берётся
