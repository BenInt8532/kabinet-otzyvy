"""Три текста ответа и что считать опубликованным.

Храним три текста. У каждого отзыва, где клиника ответила сама на площадке (старые и новые), под реальным ответом
свёрнутый «Вариант ответа модуля — показать», без сравнения текстов; опубликованные через кабинет - без пометки.
(1) снимок отправленного текста в момент «Опубликовал»; (2) правка короткого ответа не теряется; (3) ответ площадки с
историей; (4) «Отправлен, ждём на площадке», «На площадке ответа нет» через 5 дней (обе площадки) - задача снова
открыта, запись в журнал.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import timedelta

import pytest

from conftest import dobavit_zadachu
from kabinet import otvety_ploshchadki as op
from test_otvety_ploshchadki import (SEJCHAS, TEKST, csv_fajl, klient_pl, starij, vhod, zagruzit_v,  # noqa: F401
                                     zapis)


def stroka(baza, sql, *p):
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, p).fetchone()


def novyj(baza, **kw) -> int:
    kw.setdefault("otvet", "Черновик модуля: нам жаль, напишите нам")
    return dobavit_zadachu(baza, data="2026-11-20", zvezd=2, tekst=TEKST, staryj=0, novyj=1, **kw)


def test_konstanty_srokov_v_odnom_meste():
    assert op.DNEJ_DO_OTVETA_NA_PLOSHCHADKE == {"2ГИС": 5, "Яндекс": 5}      # пять дней на обеих площадках


# ---------- (1) снимок при «Опубликовал» ----------

def test_1_snimok_otpravlennogo_teksta(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = novyj(baza)
    vhod(klient_pl, "администратор")
    assert klient_pl.post(f"/otzyv/{oid}/izmenit", data={"tekst": "Правка администратора"}).status_code == 303
    assert klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"}).status_code == 303
    r = stroka(baza, "SELECT otpravlen, otpravlen_kogda, otvet, tekst_admin FROM otvety WHERE otzyv_id = ?", oid)
    assert r["otpravlen"] == "Правка администратора" and r["otpravlen_kogda"]
    assert r["otvet"] == "Черновик модуля: нам жаль, напишите нам"            # черновик не тронут
    oid2 = novyj(baza)                                                          # без правки - снимок = черновик
    klient_pl.post(f"/otzyv/{oid2}/opublikoval", data={"status_bylo": "otkryta"})
    assert stroka(baza, "SELECT otpravlen FROM otvety WHERE otzyv_id = ?", oid2)[0] == "Черновик модуля: нам жаль, напишите нам"


# ---------- (2) короткий ответ ----------

def test_2_pravka_korotkogo_ne_teryaetsya(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = novyj(baza, srok="2026-12-10T18:00:00+05:00", srok_polnyj="2026-12-12T18:00:00+05:00",
                korotkij="Короткий ответ модуля")
    vhod(klient_pl, "администратор")
    klient_pl.post(f"/otzyv/{oid}/izmenit", data={"tekst": "Короткий ответ с правкой"})
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    r = stroka(baza, "SELECT v.otpravlen_korotkij, v.tekst_admin, z.status FROM otvety v JOIN zadachi z "
                     "ON z.otzyv_id = v.otzyv_id WHERE v.otzyv_id = ?", oid)
    assert (r["status"], r["otpravlen_korotkij"]) == ("korotkij_opublikovan", "Короткий ответ с правкой")
    assert r["tekst_admin"] is None                     # второй этап начинается с полного черновика, правка - в снимке


# ---------- (3) история ответа площадки ----------

def test_3_istoriya_otveta_ploshchadki(klient_pl, okruzhenie, tmp_path):
    baza = okruzhenie["baza"]
    oid = starij(baza)
    zagruzit_v(okruzhenie, [zapis(ответ="Первый ответ клиники")])
    zagruzit_v(okruzhenie, [zapis(ответ="Клиника переписала ответ")])
    op.zagruzit(csv_fajl(tmp_path, [zapis(есть_ответ="0", дата_ответа="", ответ="")], "b.csv"), baza, sbor_polnyj=True)
    with closing(sqlite3.connect(str(baza))) as conn:
        ist = conn.execute("SELECT pl_tekst, prichina FROM otvety_pl_istoriya WHERE otzyv_id = ? ORDER BY id", (oid,)).fetchall()
    assert ist == [("Первый ответ клиники", "zamenen"), ("Клиника переписала ответ", "snyat")]
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert "Прежние ответы клиники на площадке (2)" in t and "снят с площадки 10.12.2026" in t
    assert "Первый ответ клиники" in t and "заменён клиникой" in t


# ---------- (4) что считать опубликованным ----------

@pytest.mark.parametrize("staryj", [0, 1])
def test_4a_otvet_kliniki_na_ploshchadke_variant_modulya(klient_pl, okruzhenie, staryj):
    """ИТОГ ~12:25: и старый, и новый закрыты ответом клиники; ответ клиники выше «Варианта ответа модуля»."""
    """Клиника ответила сама (zakryl «ploshchadka»), старый и новый - реальный ответ и «Вариант ответа модуля — показать»
    с черновиком; ответ «совпадает» с черновиком - пометка всё равно есть (сравнения нет)."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-11-20", zvezd=2, tekst=TEKST, staryj=staryj, novyj=1 - staryj,
                          otvet="Черновик модуля: нам жаль, напишите нам")
    zagruzit_v(okruzhenie, [zapis(ответ="Черновик модуля: нам жаль, напишите нам")])
    assert stroka(baza, "SELECT zakryl FROM zadachi WHERE otzyv_id = ?", oid)[0] == "ploshchadka"
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert "Предложенный ответ — показать" in t
    assert t.index("Ответ клиники на площадке") < t.index("Предложенный ответ — показать")


def test_4a2_novyj_s_pravkoj_potom_otvet_kliniki(klient_pl, okruzhenie):
    """Новый: в кабинете была правка, «Опубликовал» не нажимали, клиника ответила на площадке - ответ клиники считается
    ответом, наш текст не удаляется и показан как вариант модуля."""
    baza = okruzhenie["baza"]
    oid = novyj(baza)
    vhod(klient_pl, "администратор")
    klient_pl.post(f"/otzyv/{oid}/izmenit", data={"tekst": "Наша правка в кабинете"})
    zagruzit_v(okruzhenie, [zapis(ответ="Ответ клиники, написанный на площадке")])
    r = stroka(baza, "SELECT v.tekst_admin, v.otvet, z.zakryl FROM otvety v JOIN zadachi z ON z.otzyv_id = v.otzyv_id "
                     "WHERE v.otzyv_id = ?", oid)
    # ИТОГ ~12:25: задача закрыта ответом клиники, правка и черновик на месте
    assert (r["tekst_admin"], r["otvet"], r["zakryl"]) == ("Наша правка в кабинете", "Черновик модуля: нам жаль, напишите нам",
                                                             "ploshchadka")
    t = klient_pl.get(f"/otzyv/{oid}").text
    i = t.index("Предложенный ответ — показать")
    assert "Наша правка в кабинете" in t[i:] and "Черновик модуля: нам жаль, напишите нам" in t[i:]
    assert "Ответ клиники, написанный на площадке" in t


def test_4b_opublikovan_iz_kabineta_zhdem_potom_bez_pometki(klient_pl, okruzhenie):
    """Опубликовано через кабинет: до сбора - «Отправлен, ждём на площадке»; ответ пришёл (даже другой текст) - без пометки."""
    baza = okruzhenie["baza"]
    oid = novyj(baza)
    vhod(klient_pl, "администратор")
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert "Отправлен, ждём на площадке" in t and "Черновик модуля: нам жаль, напишите нам" in t
    zagruzit_v(okruzhenie, [zapis(ответ="Совсем другой текст на площадке", дата_ответа="2026-12-10")])
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert "Отправлен, ждём на площадке" not in t and "Совсем другой текст на площадке" in t
    assert "Вариант ответа модуля" not in t
    assert stroka(baza, "SELECT zakryl FROM zadachi WHERE otzyv_id = ?", oid)[0] == "администратор"


@pytest.mark.parametrize("ploshchadka, dnej, vernut", [("2ГИС", 5, True), ("2ГИС", 4, False),
                                                        ("Яндекс", 5, True), ("Яндекс", 4, False)])
def test_4c_na_ploshchadke_otveta_net(klient_pl, okruzhenie, ploshchadka, dnej, vernut):
    baza = okruzhenie["baza"]
    kogda = (SEJCHAS - timedelta(days=dnej)).isoformat(timespec="seconds")
    oid = novyj(baza, ploshchadka=ploshchadka, status="otvechena", zakryl="администратор", opublikovano_kogda=kogda,
                zakryto=kogda)
    fajl = "001-2gis" if ploshchadka == "2ГИС" else "001-yandex"
    itog = op.zagruzit(csv_fajl(okruzhenie["papka"], [zapis(файл=fajl, есть_ответ="0", дата_ответа="", ответ="")]),
                       baza, ploshchadka=ploshchadka)
    z = stroka(baza, "SELECT status, zakryl, net_na_ploshchadke, opublikovano_kogda FROM zadachi WHERE otzyv_id = ?", oid)
    zh = stroka(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = 'net_otveta_na_ploshchadke'", oid)[0]
    if vernut:
        assert (z["status"], z["zakryl"], z["net_na_ploshchadke"]) == ("otkryta", None, "2026-12-10") and zh == 1
        assert itog["kliniki"]["a"]["net_na_ploshchadke"] == 1
        vhod(klient_pl, "администратор")
        assert "На площадке ответа нет (10.12.2026)" in klient_pl.get(f"/otzyv/{oid}").text
    else:
        assert (z["status"], z["zakryl"], z["net_na_ploshchadke"]) == ("otvechena", "администратор", None) and zh == 0
