"""План 02-02, задача 1: действия управляющего в карточке — «Опубликовал», «Передать администратору», пометка передачи."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import obshchee

KLINIKA_A = 1
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
RANEE = "2026-11-30T10:00:00+05:00"
# «izmenit» убран: управляющий тоже правит черновик - проверяется наличие;
# «obratilsya» убран: форма «Обратился» общая обеим ролям (у плохих и опасных - всегда)
ADMIN_DEJSTVIYA = ("opublikoval", "peredat")


@pytest.fixture
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


def upr(klient):
    assert vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303


def adm(klient):
    assert vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303


def status(baza, otzyv_id):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute("SELECT status, komu FROM zadachi WHERE otzyv_id = ?", (otzyv_id,)).fetchone()


def forma_upr(t, oid, dejstvie):
    return f'action="/upravlyayushchij/otzyv/{oid}/{dejstvie}"' in t


def forma_adm(t, oid, dejstvie):
    return f'action="/otzyv/{oid}/{dejstvie}"' in t


def test_01_opasnyj_opublikoval_i_peredat_iz_kartochki(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный в карточке")
    upr(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert forma_upr(t, oid, "opublikoval") and forma_upr(t, oid, "peredat")
    assert ">Опубликовал<" in t and "Передать администратору" in t and 'name="kommentarij"' in t and "required" in t
    assert "«Опубликовал» — отметьте после того, как вставили ответ на площадке" in t       # под рядом кнопок
    for d in ADMIN_DEJSTVIYA:
        assert not forma_adm(t, oid, d)
    assert forma_adm(t, oid, "izmenit") and "data-izmenit" in t          # правит сам
    r = klient.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval")
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij"
    assert status(baza, oid)[0] == "otvechena"


def test_02_obychnaya_zadacha_est_opublikoval_i_peredat(klient, okruzhenie, vremya):
    # «Передать администратору» - из карточки любого отзыва, не только своего опасного
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Обычная задача администратора в карточке")
    upr(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert forma_upr(t, oid, "opublikoval")
    assert forma_upr(t, oid, "peredat") and "Передать администратору" in t
    for d in ADMIN_DEJSTVIYA:
        assert not forma_adm(t, oid, d)
    assert klient.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval").status_code == 303
    adm(klient)                                                           # у администратора задача закрыта
    assert "Обычная задача администратора в карточке" not in klient.get("/spisok").text
    assert status(baza, oid)[0] == "otvechena"


def test_03_peredannaya_administratorom_obe_formy(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Переданный администратором", status="peredana", peredal="администратор",
                          peredano_kogda=RANEE, peredano_kommentarij="Причина")
    upr(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert forma_upr(t, oid, "opublikoval") and forma_upr(t, oid, "peredat")
    for d in ADMIN_DEJSTVIYA:
        assert not forma_adm(t, oid, d)
    assert "У управляющего" in t and "У администратора" not in t  # «У управляющего» (было «Передан управляющему» / «Сейчас у управляющего»)


def test_04_zakrytaya_tolko_peredat(klient, okruzhenie, vremya):
    # опубликованный тоже можно передать; «Опубликовал» у закрытой нет
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Закрытая", status="otvechena", opublikovano_kogda=RANEE)
    upr(klient)
    r = klient.get(f"/otzyv/{oid}")
    assert r.status_code == 200
    assert not forma_upr(r.text, oid, "opublikoval")
    assert forma_upr(r.text, oid, "peredat") and "Передать администратору" in r.text


def test_05_pometka_peredachi_u_obeih_rolej(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный на передачу")
    upr(klient)
    assert klient.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "Свяжитесь с пациентом сегодня"}).status_code == 303
    for vhod in (upr, adm):
        vhod(klient)
        t = klient.get(f"/otzyv/{oid}").text
        assert "Управляющий передал администратору</strong> 01.12 12:00" in t
        assert "«Свяжитесь с пациентом сегодня»" in t


def test_06_posle_peredachi_u_administratora_ego_formy_u_upravlyayushchego_net_form(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный на передачу 2")
    upr(klient)
    klient.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "Причина"})
    t = klient.get(f"/otzyv/{oid}").text                                   # под управляющим: ход у администратора
    # опубликовать сам он по-прежнему может; передать снова (с новым комментарием) - тоже
    assert forma_upr(t, oid, "peredat") and forma_upr(t, oid, "opublikoval")
    adm(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert forma_adm(t, oid, "opublikoval") and forma_adm(t, oid, "peredat")
    assert "/upravlyayushchij/otzyv/" not in t and "Действия управляющего" not in t


def test_07_komentarij_peredachi_ekraniruetsya(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный с xss в комментарии")
    upr(klient)
    klient.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "<script>alert('xss')</script>"})
    for vhod in (upr, adm):
        vhod(klient)
        t = klient.get(f"/otzyv/{oid}").text
        assert "<script>alert('xss')" not in t and "&lt;script&gt;alert(" in t


def test_08_administrator_ne_vidit_form_upravlyayushchego(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Обычная задача для администратора")
    adm(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert forma_adm(t, oid, "opublikoval") and "У администратора" not in t
    assert "/upravlyayushchij/otzyv/" not in t
    assert klient.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval").status_code == 403
    assert status(baza, oid)[0] == "otkryta"
