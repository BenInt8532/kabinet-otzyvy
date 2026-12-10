"""План 01-03, задача 2: надёжность паролей, ограничение попыток, изоляция клиники, экран управляющего."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import schet, stroki_ids
from kabinet import nastrojki, obshchee

KLINIKA_A, KLINIKA_B = 1, 2


def test_logini_admin_uprav(klient):
    """Логины на английском — admin и uprav; русские больше не входят."""
    post = lambda login, parol: klient.post("/vhod", data={"klinika_id": str(KLINIKA_A), "login": login, "parol": parol})
    assert post("администратор", PAROL_ADMIN).status_code == 401
    assert post("admin", PAROL_ADMIN).status_code == 303
    klient.post("/vyhod")
    assert post("uprav", PAROL_UPRAV).status_code == 303


def zapros(baza, sql, *args):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(sql, args).fetchall()


def test_1_parol_nadezhnyj():
    for horoshij in ("Proverka-Admin-2026!", "Proverka-Uprav-2026!", "abc1234567", "длинный-пароль"):
        assert nastrojki.parol_nadezhnyj(horoshij), horoshij
    for plohoj in ("abcdefghij", "admin12", "12345", "", "1234567890", "PASSWORD", "Администратор", "!!!!!!!!!!!!"):
        assert not nastrojki.parol_nadezhnyj(plohoj), plohoj


def test_2_prostoj_parol_ne_otkryvaet_vhod(klient, monkeypatch, capsys):
    monkeypatch.setenv("KABINET_PAROL_ADMIN", "12345")
    r = vojti(klient, KLINIKA_A, "администратор", "12345")
    assert r.status_code == 401
    assert klient.get("/spisok").status_code == 303                    # входа нет
    assert vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303   # другая роль не пострадала
    capsys.readouterr()
    assert nastrojki.main(["--proverka"]) == 0
    vyvod = capsys.readouterr().out
    assert "KABINET_PAROL_ADMIN: задан, но слишком простой" in vyvod
    assert "KABINET_PAROL_UPRAV: задан" in vyvod
    assert "12345" not in vyvod and PAROL_UPRAV not in vyvod           # значения не печатаются


def test_3_pyat_neudach_zakryvayut_vhod_na_15_minut(klient, monkeypatch):
    t0 = datetime.now(obshchee.TZ)
    chasy = [t0]
    monkeypatch.setattr(obshchee, "seychas", lambda: chasy[0])
    for _ in range(5):
        assert vojti(klient, KLINIKA_A, "администратор", "neverno-neverno").status_code == 401
        chasy[0] += timedelta(seconds=10)
    # шестая попытка с ВЕРНЫМ паролем - всё равно отказ, пароль не проверяется
    r = vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN)
    assert r.status_code == 429 and "Слишком много попыток" in r.text
    assert klient.get("/spisok").status_code == 303
    # счёт по адресу, а не по клинике - другая клиника с того же адреса тоже закрыта
    assert vojti(klient, KLINIKA_B, "администратор", PAROL_ADMIN).status_code == 429
    assert vojti(klient, 999, "управляющий", PAROL_UPRAV).status_code == 429
    # через 15 минут вход снова возможен
    chasy[0] = t0 + timedelta(minutes=16)
    r = vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN)
    assert r.status_code == 303 and r.headers["location"] == "/spisok"


def test_4_uspeshnyj_vhod_obnulyaet_schetchik(klient):
    for _ in range(2):          # 4 + 4 неудач подряд были бы блокировкой, если бы успех не обнулял счётчик
        for _ in range(4):
            assert vojti(klient, KLINIKA_A, "администратор", "neverno-neverno").status_code == 401
        assert vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303


def test_5_klinika_ne_menyaetsya_parametrom(klient, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, klinika_id=KLINIKA_A, tekst="Отзыв клиники А ПАРАМ")
    dobavit_zadachu(baza, klinika_id=KLINIKA_B, tekst="Отзыв клиники Б ПАРАМ")
    assert vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303
    for url in ("/spisok", f"/spisok?klinika_id={KLINIKA_B}", f"/otzyvy?klinika_id={KLINIKA_B}&period=vse",
                f"/otvechennye?klinika_id={KLINIKA_B}"):      # /otvechennye -> «Все отзывы»
        t = klient.get(url, follow_redirects=True).text
        assert "Клиника А" in t and "Отзыв клиники Б ПАРАМ" not in t
    assert "Отзыв клиники А ПАРАМ" in klient.get(f"/spisok?klinika_id={KLINIKA_B}").text


def test_6_ekran_upravlyayushchego(klient, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный отзыв ЖДЁТ")
    peredannyj = dobavit_zadachu(baza, tekst="Отзыв, переданный ПЕРЕДАН", status="peredana", peredal="администратор",
                                 peredano_kogda="2026-12-01T09:05:00+05:00", peredano_kommentarij="Пациент грозит жалобой")
    chuzhoj = dobavit_zadachu(baza, klinika_id=KLINIKA_B, tekst="Чужой переданный ЧУЖОЙ", status="peredana",
                              peredal="администратор", peredano_kogda="2026-12-01T09:06:00+05:00", peredano_kommentarij="Чужая причина")
    ozhidaemo = zapros(baza, "SELECT COUNT(*) FROM zadachi WHERE klinika_id = ? AND komu = 'upravlyayushchij' "
                             "AND status IN ('otkryta', 'korotkij_opublikovan')", KLINIKA_A)[0][0]
    assert ozhidaemo >= 1
    r = vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV)
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij"
    t = klient.get("/upravlyayushchij").text
    assert "Требует вашего внимания" in t
    stroki = stroki_ids(t, "vnimanie")                                  # опасные и переданные - строки одного списка
    # число блока - сумма трёх частей; строки «Ответить» - число своей части
    assert schet(t, "otvetit") == len(stroki) >= ozhidaemo + 1
    assert schet(t, "vnimanie") == len(stroki) + schet(t, "razobrat") + schet(t, "prosrocheno-admin")
    assert peredannyj in stroki and "Отзыв, переданный ПЕРЕДАН" in t
    assert "ЧУЖОЙ" not in t and "Чужая причина" not in t               # другая клиника
    assert f'href="/otzyv/{peredannyj}"' in t
    karta = klient.get(f"/otzyv/{peredannyj}")
    assert karta.status_code == 200 and "Пациент грозит жалобой" in karta.text
    assert "Администратор передал управляющему</strong> 01.12 09:05" in karta.text      # кто и когда передал - в карточке
    # формы администратора управляющему не видны (форма управляющего - /upravlyayushchij/otzyv/…); «Обратился» общая
    for forma in ("opublikoval", "peredat"):
        assert f'action="/otzyv/{peredannyj}/{forma}"' not in karta.text
    # переданный ему отзыв управляющий правит сам - «Изменить» есть
    assert f'action="/otzyv/{peredannyj}/izmenit"' in karta.text and "data-izmenit" in karta.text
    assert chuzhoj


def test_7_pustoj_spisok_peredannyh(klient):
    assert vojti(klient, KLINIKA_B, "управляющий", PAROL_UPRAV).status_code == 303
    t = klient.get("/upravlyayushchij").text           # «переданных нет» - внутри единого списка внимания
    assert schet(t, "otvetit") == len(stroki_ids(t, "vnimanie"))
    assert schet(t, "vnimanie") == (schet(t, "otvetit") + schet(t, "razobrat") + schet(t, "prosrocheno-admin"))


def test_8_roli_ne_podmenyayutsya(klient):
    assert vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303
    assert klient.get("/upravlyayushchij").status_code == 403
    assert vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303   # новый вход заменяет сессию
    assert klient.get("/spisok").status_code == 403
    r = klient.get("/otvechennye", follow_redirects=False)        # отдельной страницы нет - «Все отзывы» управляющего
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij/vse"


def test_10_stil_i_osnova_stranic(klient):
    css = (nastrojki.KOREN / "kabinet" / "static" / "stil.css").read_text(encoding="utf-8")
    for tekst in ("#0e7c7b", "#123a3a", "@media (max-width: 820px)", "details[open] summary", "grid-template-columns: 300px 1fr"):
        assert tekst in css, tekst
    assert klient.get("/static/stil.css").status_code == 200
    vhod = klient.get("/")
    assert 'name="viewport"' in vhod.text and 'autocomplete="current-password"' in vhod.text
    vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN)
    stranica = klient.get("/spisok").text
    assert 'name="viewport"' in stranica and 'action="/vyhod"' in stranica
    assert "Клиника А" in stranica and "Администратор" in stranica      # название клиники и роль в верхней полосе
    # «Отвеченные» - частью «Все отзывы», в шапке - «Главная · Все отзывы»
    assert stranica.count('href="/otvechennye"') == 0 and stranica.count('href="/otzyvy"') == 1


def test_9_vhod_zakryt_esli_parolej_net(klient, monkeypatch):
    monkeypatch.setenv("KABINET_PAROL_ADMIN", "12345")
    monkeypatch.setenv("KABINET_PAROL_UPRAV", "admin")
    for r in (klient.get("/"), vojti(klient, KLINIKA_A, "администратор", "12345")):
        assert r.status_code == 503
        assert "Вход временно недоступен" in r.text
        assert "KABINET_" not in r.text                               # имена переменных - только в консоль
