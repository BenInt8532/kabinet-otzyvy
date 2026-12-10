"""Исправления по проверке кода.

Часть находок проверяется в test_zhurnal.py (test_08, test_08a, test_08b), test_upr_period.py и test_arhiv_bloki.py,
test_demo_po_klinikam.py (test_05a).
"""
from __future__ import annotations

import html
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, stroki_ids, svedeniya
from kabinet import obshchee, svodka, vazhnoe

KLINIKA_A = 1
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)


@pytest.fixture
def kl(okruzhenie, monkeypatch):
    """Клиент с пустыми файлами клиник: в базе только то, что добавил тест."""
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


def upr(kl):
    assert vojti(kl, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303


def adm(kl):
    assert vojti(kl, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303


def zadacha(baza, otzyv_id) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (otzyv_id,)).fetchone())


# ---------- M-1: старый отзыв находится поиском - через «за всё время» ----------

def test_m1_poisk_nahodit_staryj_otzyv(kl, okruzhenie):
    """Поиск ищет в выбранных датах (по умолчанию - 30 дней); ссылка «за всё время» помнит поиск
    и ставит даты от самого раннего отзыва - так старый отзыв находится."""
    baza = okruzhenie["baza"]
    staryj = dobavit_zadachu(baza, tekst="Отзыв СЛОВОПОИСКА давний", data="2026-10-02")        # 60 дней назад
    adm(kl)
    assert f'href="/otzyv/{staryj}"' not in kl.get("/otzyvy").text                       # без поиска - месяц
    t = kl.get("/otzyvy", params={"q": "словопоиска"}).text
    assert "Ничего не найдено" in t                                                       # в выбранных датах - нет
    # ссылка «за всё время» стала кнопкой периода «Всё время» (тот же адрес, помнит поиск)
    ssylka = re.search(r'<a class="b" href="([^"]+)" id="za-vse-vremya">Всё время</a>', t).group(1)
    assert html.unescape(ssylka) == "/otzyvy?period=vse&q=%D1%81%D0%BB%D0%BE%D0%B2%D0%BE%D0%BF%D0%BE%D0%B8%D1%81%D0%BA%D0%B0"
    t = kl.get(html.unescape(ssylka)).text
    assert f'href="/otzyv/{staryj}"' in t and "Ничего не найдено" not in t
    assert 'id="vse-s" name="s" value="2026-10-02"' in t                                  # от самого раннего отзыва
    # свои даты ограничивают поиск
    assert "Ничего не найдено" in kl.get("/otzyvy", params={"q": "словопоиска", "s": "2026-11-01", "po": "2026-12-01"}).text
    upr(kl)
    assert staryj not in stroki_ids(kl.get("/upravlyayushchij/vse", params={"q": "словопоиска"}).text, "vse")
    assert staryj in stroki_ids(kl.get("/upravlyayushchij/vse", params={"q": "словопоиска", "period": "vse"}).text, "vse")


# ---------- M-2: массовая передача не открывает отвеченные ----------

def test_m2_massovaya_peredacha_propuskaet_otvechennye(kl, okruzhenie):
    baza = okruzhenie["baza"]
    otv1 = dobavit_zadachu(baza, tekst="Отвечен 1", status="otvechena", zakryto="2026-11-30T10:00:00+05:00",
                           zakryl="администратор")
    otv2 = dobavit_zadachu(baza, tekst="Отвечен 2", status="otvechena", zakryto="2026-11-30T10:00:00+05:00")
    otkr = dobavit_zadachu(baza, tekst="Открыт")
    upr(kl)
    r = kl.post("/upravlyayushchij/peredat-neskolko",
                data={"otzyv_id": [str(otv1), str(otv2), str(otkr)], "kommentarij": "Все разом"})
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij/vse?peredano=1&propushcheno=2"
    for oid in (otv1, otv2):
        z = zadacha(baza, oid)
        assert (z["status"], z["peredal"], z["zakryl"]) == ("otvechena", None, z["zakryl"]), oid
    assert zadacha(baza, otv1)["zakryl"] == "администратор"
    assert zadacha(baza, otkr)["peredal"] == "управляющий"
    t = kl.get(r.headers["location"]).text
    # две короткие фразы
    assert "Передано администратору: 1 отзыв. 2 уже отвеченных не переданы — их передают по одному из карточки." in t
    # из карточки отвеченный по-прежнему можно передать (по одному, осознанно)
    assert kl.post(f"/upravlyayushchij/otzyv/{otv2}/peredat", data={"kommentarij": "Перепишите"}).status_code == 303
    assert zadacha(baza, otv2)["status"] == "otkryta"


# ---------- M-3: отзыв без даты не пропадает ----------

def test_m3_opasnyj_bez_daty_viden(kl, okruzhenie):
    baza = okruzhenie["baza"]
    opas = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный БЕЗ ДАТЫ", data="", novyj=0, staryj=1,
                           opasnyj='["ugroza"]', kopiya_upr='["opasnyj"]')
    with obshchee.soedinenie(baza) as conn:
        v = vazhnoe.vazhnoe_seychas(conn, KLINIKA_A)
        assert opas in [e["otzyv_id"] for e in v["opasnye"]]
        assert svodka.za_period(conn, KLINIKA_A, "mesyac")["merila"]["opasnye_bez_vnimaniya"]["n"] == 1
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    assert opas in stroki_ids(t, "vnimanie")
    assert opas in stroki_ids(kl.get("/upravlyayushchij/vse", params={"period": "vse"}).text, "vse")


def test_m3_staryj_bez_daty_vydayotsya_administratoru(kl, okruzhenie):
    from kabinet import ochered
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Старый БЕЗ ДАТЫ", data="", novyj=0, staryj=1)
    with obshchee.soedinenie(baza) as conn:
        assert ochered.starye_ostalos(conn, KLINIKA_A, SEJCHAS.date()) == 1
        assert ochered.vydat_starye(conn, KLINIKA_A, SEJCHAS.date()) == 1
    assert zadacha(baza, oid)["vydano_den"] == SEJCHAS.date().isoformat()


# ---------- M-5: плитка и «Требует вашего внимания» считают одинаково ----------

def test_m5_peredannyj_opasnyj_v_plitke_i_vo_vnimanii(kl, okruzhenie):
    baza = okruzhenie["baza"]
    opas = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный ПЕРЕДАН", opasnyj='["vred"]',
                           kopiya_upr='["opasnyj"]')
    grub = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Грубость не опасная", kopiya_upr='["grubost"]',
                           srok="2026-12-02T23:59:59+05:00")
    with obshchee.soedinenie(baza) as conn, conn:
        conn.execute("UPDATE razbor SET komu = 'administrator' WHERE otzyv_id = ?", (grub,))   # грубость - не опасный
    upr(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{opas}/peredat", data={"kommentarij": "Позвоните"}).status_code == 303
    with obshchee.soedinenie(baza) as conn:
        v = vazhnoe.vazhnoe_seychas(conn, KLINIKA_A)
        plitka = svodka.za_period(conn, KLINIKA_A, "mesyac")["merila"]["opasnye_bez_vnimaniya"]["n"]
    assert [e["otzyv_id"] for e in v["opasnye"]] == [opas] and plitka == 1 == len(v["opasnye"])
    t = kl.get("/upravlyayushchij").text
    assert "Опасные отзывы без ответа" in t and "сейчас, не зависит от периода" in t
    # опасный, который управляющий передал, - не в «Ответить», а строкой для сведения (плитка его по-прежнему считает)
    assert opas not in stroki_ids(t, "vnimanie")
    sv = svedeniya(t, "opasnye-u-admina")
    assert ">Опасных у администратора (вы передали): 1</summary>" in sv and f'href="/otzyv/{opas}"' in sv


# ---------- L-2: необычные цифры в адресе и форме - не 500 ----------

def test_l2_neobychnye_cifry_ne_500(kl):
    adm(kl)
    assert kl.get("/spisok", params={"vzyato": "²"}).status_code == 200
    upr(kl)
    assert kl.get("/upravlyayushchij", params={"peredano": "²"}).status_code == 200
    assert kl.get("/upravlyayushchij/vse", params={"peredano": "99999999999999999999", "propushcheno": "²"}).status_code == 200
    for kid in ("²", "99999999999999999999"):
        assert kl.post("/vhod", data={"klinika_id": kid, "login": "admin", "parol": "x"}).status_code < 500
