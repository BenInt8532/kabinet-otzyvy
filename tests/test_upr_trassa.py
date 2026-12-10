"""План 02-01, задача 1 (tracer): вход «управляющий» -> «Важное сейчас» с опасными из базы -> карточка -> «Опубликовал»."""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import metki_stroki, razdel, schet, stroki_ids
from kabinet import nastrojki, obshchee, sroki

KLINIKA_A, KLINIKA_B = 1, 2
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
OTKRYTA_Z = "2026-11-30T10:00:00+05:00"
REAL_PAPKA = nastrojki.KOREN / "cepochka" / "tablicy"     # таблица тем цепочки модуля


@pytest.fixture
def vremya(monkeypatch):
    """Фиксированное «сейчас»: 01.12.2026 12:00 по Алматы; окно данных - с 01.12.2025."""
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


def zapros(baza, sql, *args):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(sql, args).fetchall()


def upr(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "управляющий", PAROL_UPRAV).status_code == 303


def adm(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


def opasnyj(baza, **polya):
    return dobavit_zadachu(baza, komu="upravlyayushchij", **polya)


def sostoyanie(baza, otzyv_id):
    status, tekst_admin, korotkij_kogda, opublikovano, zakryto = zapros(
        baza, "SELECT z.status, v.tekst_admin, z.korotkij_opublikovan_kogda, z.opublikovano_kogda, z.zakryto "
              "FROM zadachi z JOIN otvety v ON v.otzyv_id = z.otzyv_id WHERE z.otzyv_id = ?", otzyv_id)[0]
    return status, tekst_admin, bool(korotkij_kogda), bool(opublikovano), bool(zakryto)


def test_01_opasnye_svoej_kliniki_za_god(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    upr(klient)
    assert "Требует вашего внимания" in klient.get("/upravlyayushchij").text
    fon = schet(klient.get("/upravlyayushchij").text, "vnimanie")      # опасные из файла клиники А
    pervyj = opasnyj(baza, tekst="Опасный ОДИН вред", zvezd=1, opasnyj='["vred"]', data="2026-11-30", otvet="Ответ опасному ОДИН")
    vtoroj = opasnyj(baza, tekst="Опасный ДВА угроза", zvezd=2, opasnyj='["ugroza", "chek"]', data="2026-11-29", otvet="")
    opasnyj(baza, tekst="Опасный СТАРЫЙ", data="2025-11-30", novyj=0, staryj=1)            # старше 12 месяцев
    opasnyj(baza, tekst="Опасный ЗАКРЫТ", status="otvechena", opublikovano_kogda=OTKRYTA_Z, zakryto=OTKRYTA_Z)
    opasnyj(baza, tekst="Опасный ЧУЖОЙ", klinika_id=KLINIKA_B)
    t = klient.get("/upravlyayushchij").text
    assert schet(t, "vnimanie") == fon + 2
    verh = razdel(t, "vnimanie")            # закрытый опасный честно виден ниже, в списке «выполнено»
    for lishnij in ("Опасный СТАРЫЙ", "Опасный ЗАКРЫТ", "Опасный ЧУЖОЙ"):
        assert lishnij not in verh
    # закрытый опасный без причин «На разбор» на дашборде - только в числах таблицы жалоб;
    # строкой он виден в «Просмотреть все отзывы» (раньше - в списке «Отзывы под риском», теперь убранном)
    vse = klient.get("/upravlyayushchij/vse").text
    assert "Опасный ЗАКРЫТ" in vse and "Опасный ЧУЖОЙ" not in t + vse
    for tekst in ("Опасный ОДИН вред", "Опасный ДВА угроза", "30.11.2026", "29.11.2026", "★★"):
        assert tekst in verh, tekst
    # метки словами управляющего, не виды цепочки
    assert ("Риск для здоровья", "s1-hi") in metki_stroki(t, pervyj)
    assert {("Грозят жалобой или судом", "s1-hi"), ("Вопрос по деньгам", "s1-hi")} <= set(metki_stroki(t, vtoroj))
    assert "вред здоровью" not in t and "махинации с оплатой" not in t
    # готовый ответ, заготовка и подпись переехали в карточку
    k1, k2 = klient.get(f"/otzyv/{pervyj}").text, klient.get(f"/otzyv/{vtoroj}").text
    # полный черновик вместо «Готовый короткий ответ»; короткой заготовки у пустого ответа нет
    for tekst in ("2ГИС", "Черновик ответа", "Ответ опасному ОДИН"):
        assert tekst in k1, tekst
    assert "Готовый короткий ответ" not in k1 + k2
    assert "Мы разберёмся в ситуации и вернёмся с ответом." not in k2
    assert f'href="/otzyv/{pervyj}"' in verh and f'href="/otzyv/{vtoroj}"' in verh


def test_02_poryadok_novye_vyshe_starshih_potom_data(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    opasnyj(baza, tekst="ПОРЯДОК-старый-свежий", data="2026-11-30", novyj=0, staryj=1)
    opasnyj(baza, tekst="ПОРЯДОК-новый-давний", data="2026-11-26", novyj=1)
    opasnyj(baza, tekst="ПОРЯДОК-новый-свежий", data="2026-11-30", novyj=1)
    upr(klient)
    t = razdel(klient.get("/upravlyayushchij").text, "vnimanie")
    # красное («Без ответа» - больше суток) выше; дальше свежие, при равной дате больший id выше
    a, b, c = (t.index(x) for x in ("ПОРЯДОК-новый-давний", "ПОРЯДОК-новый-свежий", "ПОРЯДОК-старый-свежий"))
    assert a < b < c


def test_03_pravka_administratora_vazhnee_otveta_cepochki(klient, okruzhenie, vremya):
    oid = opasnyj(okruzhenie["baza"], tekst="Отзыв с правкой", otvet="Ответ цепочки ЦЕП", tekst_admin="Правка АДМ")
    upr(klient)
    assert "Правка АДМ" not in klient.get("/upravlyayushchij").text         # на экране готовых ответов нет
    karta = klient.get(f"/otzyv/{oid}").text
    assert "Правка АДМ" in karta and "Ответ цепочки ЦЕП" not in karta


def test_04_kartochka_opasnogo_otkryvaetsya(klient, okruzhenie, vremya):
    oid = opasnyj(okruzhenie["baza"], tekst="Отзыв для карточки КАРТ", otvet="Черновик КАРТ")
    upr(klient)
    assert f'href="/otzyv/{oid}"' in klient.get("/upravlyayushchij").text
    r = klient.get(f"/otzyv/{oid}")
    assert r.status_code == 200 and "Отзыв для карточки КАРТ" in r.text


def test_05_opublikoval_zakryvaet_i_ubiraet_iz_opasnyh(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный на закрытие", otvet="Ответ", kopiya_upr='["opasnyj"]')     # причины - как пишет импорт
    upr(klient)
    do = schet(klient.get("/upravlyayushchij").text, "otvetit")
    r = klient.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval")
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij"
    assert sostoyanie(baza, oid) == ("otvechena", None, False, True, True)
    t = klient.get("/upravlyayushchij").text
    # уходит из «Ответить» в «Выполнено важное за неделю»; ответил сам управляющий -
    # в «Проверить» не попадает и метки «Ждёт проверки» нет (сам себя он не проверяет)
    assert schet(t, "otvetit") == do - 1 and "Опасный на закрытие" not in razdel(t, "otvetit")
    assert "Опасный на закрытие" not in razdel(t, "razobrat")
    v = razdel(t, "vypolneno")
    stroka_v = v[v.index(f'href="/otzyv/{oid}"'):]
    assert "Опасный на закрытие" in v and "Ждёт проверки" not in stroka_v[:stroka_v.index("</a>")]


def test_06_dva_etapa_kak_u_administratora(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]

    def para(tekst):
        return dobavit_zadachu(baza, tekst=tekst, srok="2026-12-02T23:59:59+05:00", srok_polnyj="2026-12-04T23:59:59+05:00",
                               korotkij="Короткая заготовка", tekst_admin="Правка до публикации")

    u, a = para("Двухэтапная для управляющего"), para("Двухэтапная для администратора")
    upr(klient)
    assert klient.post(f"/upravlyayushchij/otzyv/{u}/opublikoval").status_code == 303
    pervyj_u = sostoyanie(baza, u)
    assert pervyj_u == ("korotkij_opublikovan", None, True, False, False)       # заготовка короткого ушла, правка сброшена
    assert klient.post(f"/upravlyayushchij/otzyv/{u}/opublikoval").status_code == 303
    vtoroj_u = sostoyanie(baza, u)
    assert vtoroj_u == ("otvechena", None, True, True, True)
    adm(klient)                                                                    # те же два шага у администратора
    assert klient.post(f"/otzyv/{a}/opublikoval").status_code == 303
    assert sostoyanie(baza, a) == pervyj_u
    assert klient.post(f"/otzyv/{a}/opublikoval").status_code == 303
    assert sostoyanie(baza, a) == vtoroj_u


def test_07_peredannaya_zakryvaetsya_srazu(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Передана управляющему ПЕР", status="peredana", peredal="администратор",
                          peredano_kogda="2026-12-01T09:05:00+05:00", peredano_kommentarij="Причина",
                          srok_polnyj="2026-12-04T23:59:59+05:00", korotkij="Короткая заготовка")
    upr(klient)
    assert klient.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval").status_code == 303
    assert sostoyanie(baza, oid)[0] == "otvechena"


def test_08_povtornoe_nazhatie_nichego_ne_menyaet(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Уже закрыт", status="otvechena", opublikovano_kogda=OTKRYTA_Z, zakryto=OTKRYTA_Z)
    do = zapros(baza, "SELECT status, opublikovano_kogda, zakryto, korotkij_opublikovan_kogda FROM zadachi WHERE otzyv_id = ?", oid)
    upr(klient)
    r = klient.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval")
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij"
    assert zapros(baza, "SELECT status, opublikovano_kogda, zakryto, korotkij_opublikovan_kogda FROM zadachi WHERE otzyv_id = ?", oid) == do
    assert do[0][1] == OTKRYTA_Z


def test_09_roli_i_chuzhie_otzyvy(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    svoj = opasnyj(baza, tekst="Свой опасный СВ", otvet="Ответ")
    chuzhoj = opasnyj(baza, tekst="Чужой опасный ЧУ", klinika_id=KLINIKA_B)
    adm(klient)
    assert klient.post(f"/upravlyayushchij/otzyv/{svoj}/opublikoval").status_code == 403
    assert klient.get("/upravlyayushchij").status_code == 403
    upr(klient)
    assert klient.post(f"/upravlyayushchij/otzyv/{chuzhoj}/opublikoval").status_code == 404
    assert klient.get(f"/otzyv/{chuzhoj}").status_code == 404
    assert sostoyanie(baza, svoj)[0] == "otkryta" and sostoyanie(baza, chuzhoj)[0] == "otkryta"


def test_10_peredannye_administratorom_s_prichinoj(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Отзыв, переданный ПЕРЕДАН", status="peredana", peredal="администратор",
                          peredano_kogda="2026-12-01T09:05:00+05:00", peredano_kommentarij="Пациент угрожает судом")
    dobavit_zadachu(baza, klinika_id=KLINIKA_B, tekst="Чужой переданный ЧУЖОЙ", status="peredana", peredal="администратор",
                    peredano_kogda="2026-12-01T09:06:00+05:00", peredano_kommentarij="Чужая причина")
    upr(klient)
    t = klient.get("/upravlyayushchij").text
    assert "Отзыв, переданный ПЕРЕДАН" in razdel(t, "vnimanie")
    assert f'href="/otzyv/{oid}"' in razdel(t, "vnimanie")
    karta = klient.get(f"/otzyv/{oid}").text          # «кто передал» и «почему» - в карточке
    assert "Администратор передал управляющему</strong> 01.12 09:05" in karta
    assert "«Пациент угрожает судом»" in karta
    assert "ЧУЖОЙ" not in t and "Чужая причина" not in t


def test_11_dostup_po_roli_i_vyhod(klient):
    adm(klient)
    assert klient.get("/upravlyayushchij").status_code == 403
    upr(klient)
    assert klient.get("/upravlyayushchij").status_code == 200
    klient.post("/vyhod")
    assert klient.get("/upravlyayushchij").status_code == 303


def test_12_shov_dlya_voln2_i_ekranirovanie(klient, okruzhenie, vremya):
    opasnyj(okruzhenie["baza"], tekst="<script>alert(1)</script> опасный", otvet="<script>alert(2)</script> ответ")
    upr(klient)
    t = klient.get("/upravlyayushchij").text
    assert "<script>alert" not in t and "&lt;script&gt;alert" in t
    html_shablona = (nastrojki.KOREN / "kabinet" / "templates" / "upravlyayushchij.html").read_text(encoding="utf-8")
    assert '{% include "_svodka.html" %}' in html_shablona     # обзор - обязательная шапка


def test_realnye_dannye_test_clinic(okruzhenie, monkeypatch):
    """Демо Test Clinic: экран управляющего на файлах Test Clinic (обезличенные записи настоящего разбора) вместо
    файлов настоящей клиники."""
    from datetime import date
    from demo_test_clinic import KOD, konfig_test_clinic
    monkeypatch.setenv("KABINET_KLINIKI", str(konfig_test_clinic(okruzhenie["papka"] / "razbor", date.today())))
    if (REAL_PAPKA / "tablica-v5.json").exists():
        monkeypatch.setenv("KABINET_TABLICA", str(REAL_PAPKA / "tablica-v5.json"))
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as klient:     # lifespan импортирует файлы клиники во временную БД
        baza = nastrojki.poluchit().baza
        kid = zapros(baza, "SELECT id FROM kliniki WHERE kod = ?", KOD)[0][0]
        nachalo = sroki.minus_mesyacy(obshchee.seychas().date(), 12).isoformat()
        sql = ("SELECT COUNT(*) FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id WHERE z.klinika_id = ? "
               "AND z.komu = 'upravlyayushchij' AND z.status IN ('otkryta', 'korotkij_opublikovan') AND o.data >= ?")
        ozhidaemo = zapros(baza, sql, kid, nachalo)[0][0]
        assert ozhidaemo > 0
        upr(klient, kid)
        t = klient.get("/upravlyayushchij").text
        stroki = stroki_ids(t, "otvetit")                               # часть «Ответить»
        assert schet(t, "otvetit") == len(stroki) >= ozhidaemo           # плюс переданные и «нужна помощь сейчас»
        # число блока = сумма всех пяти частей (marshruty_upravlyayushchij: «Ответить», «Идёт разбор», «Проверить»,
        # «Просрочено администратором», «Пациент вышел на связь»); раньше сверялось только с двумя - падало на живых данных
        chasti = ("otvetit", "idet-razbor", "razobrat", "prosrocheno-admin", "svyaz")
        assert schet(t, "vnimanie") == sum(schet(t, k) for k in chasti)
        # первый опасный (маршрут цепочки r.komu): у грубости управляющего черновик обычный, не «готовый короткий»
        pervyj = zapros(baza, "SELECT o.id FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id JOIN razbor r ON r.otzyv_id = o.id "
                              "WHERE z.klinika_id = ? AND r.komu = 'upravlyayushchij' "
                              "AND z.komu = 'upravlyayushchij' AND z.status IN ('otkryta', 'korotkij_opublikovan') "
                              "AND o.data >= ? ORDER BY o.id", kid, nachalo)[0][0]
        assert pervyj in stroki
        karta = klient.get(f"/otzyv/{pervyj}").text
        assert "Готовый короткий ответ" not in karta and f"/upravlyayushchij/otzyv/{pervyj}/opublikoval" in karta
        assert klient.post(f"/upravlyayushchij/otzyv/{pervyj}/opublikoval").status_code == 303
        assert schet(klient.get("/upravlyayushchij").text, "otvetit") == len(stroki) - 1
        assert zapros(baza, sql, kid, nachalo)[0][0] == ozhidaemo - 1
