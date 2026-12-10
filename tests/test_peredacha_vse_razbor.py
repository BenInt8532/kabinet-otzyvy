"""Передача, «Просмотреть все» и «На разбор».

Управляющий передаёт администратору из карточки любого отзыва (в том числе опубликованного), хозяин один; у
администратора нет «Управляющий тоже видит»; «Просмотреть все» у администратора и управляющего; «Опубликовал» снимает
задачу, «На разбор» - опасный, грубость, лечение, к руководству (без предложений).
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import date, datetime

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, stroki_ids
from kabinet import obshchee, sroki

KLINIKA_A, KLINIKA_B = 1, 2
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
RANEE = "2026-11-30T10:00:00+05:00"
SROK_PEREDACHI = sroki.konec_dnya(date(2026, 12, 2))


@pytest.fixture
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


@pytest.fixture
def klient_pustoj(okruzhenie, vremya):
    """Клиент с пустыми файлами клиник: в базе только то, что добавил тест."""
    from fastapi.testclient import TestClient
    pusto = okruzhenie["papka"] / "pusto.jsonl"
    pusto.write_text("", encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    for k in konfig:
        k["istochnik"] = str(pusto)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c


def upr(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "управляющий", PAROL_UPRAV).status_code == 303


def adm(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


def zadacha(baza, otzyv_id) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (otzyv_id,)).fetchone())


def peredat(klient, otzyv_id, kommentarij="Свяжитесь с пациентом КОММ"):
    return klient.post(f"/upravlyayushchij/otzyv/{otzyv_id}/peredat", data={"kommentarij": kommentarij})


def opublikovannyj(baza, **polya):
    return dobavit_zadachu(baza, status="otvechena", opublikovano_kogda=RANEE, zakryto=RANEE, zakryl="администратор",
                           srok="2026-11-30T23:59:59+05:00", **polya)


# ---------- передача из любой карточки ----------

def test_01_opublikovannyj_snova_otkryt_u_administratora(klient_pustoj, okruzhenie):
    """Tracer: опубликованный -> передача с комментарием -> у администратора в «Переданы управляющим» -> карточка."""
    baza = okruzhenie["baza"]
    oid = opublikovannyj(baza, tekst="Опубликованный ОПУБ", srok_polnyj="2026-12-05T23:59:59+05:00")
    upr(klient_pustoj)
    karta = klient_pustoj.get(f"/otzyv/{oid}").text
    assert f'action="/upravlyayushchij/otzyv/{oid}/peredat"' in karta and "Ответ уже опубликован" in karta
    r = peredat(klient_pustoj, oid)
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij?peredano=1"
    z = zadacha(baza, oid)
    assert (z["komu"], z["status"], z["peredal"], z["peredano_kommentarij"]) == (
        "administrator", "otkryta", "управляющий", "Свяжитесь с пациентом КОММ")
    assert sroki.iz_iso(z["peredano_kogda"]) == SEJCHAS
    assert sroki.iz_iso(z["srok"]) == SROK_PEREDACHI                           # как у передачи своего опасного
    assert z["srok_polnyj"] is None and z["zakryto"] is None and z["zakryl"] is None
    adm(klient_pustoj)
    t = klient_pustoj.get("/spisok").text
    assert stroki_ids(t, "ot-upravlyayushchego") == [oid]
    assert "Опубликованный ОПУБ" not in klient_pustoj.get("/otvechennye").text   # из «Отвеченных» ушёл: хозяин один
    karta = klient_pustoj.get(f"/otzyv/{oid}").text
    assert "Управляющий передал администратору" in karta and "«Свяжитесь с пациентом КОММ»" in karta
    assert f'action="/otzyv/{oid}/opublikoval"' in karta                          # администратор снова может ответить


def test_02_opublikovannyj_staryj_bez_sroka(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    oid = opublikovannyj(baza, tekst="Старый опубликованный", data="2026-03-01", novyj=0, staryj=1)
    upr(klient_pustoj)
    assert peredat(klient_pustoj, oid).status_code == 303
    z = zadacha(baza, oid)
    assert (z["komu"], z["status"], z["srok"]) == ("administrator", "otkryta", None)
    adm(klient_pustoj)
    assert stroki_ids(klient_pustoj.get("/spisok").text, "ot-upravlyayushchego") == [oid]


def test_03_otkrytaya_zadacha_administratora(klient_pustoj, okruzhenie):
    """Обычная открытая задача администратора: остаётся открытой со своим сроком и уходит в «Переданы управляющим»."""
    baza = okruzhenie["baza"]
    srok = "2026-12-03T23:59:59+05:00"
    oid = dobavit_zadachu(baza, tekst="Обычная ОБЫЧ", srok=srok)
    s_korotkim = dobavit_zadachu(baza, tekst="С коротким", status="korotkij_opublikovan", korotkij_opublikovan_kogda=RANEE,
                                 srok="2026-11-30T23:59:59+05:00", srok_polnyj="2026-12-04T23:59:59+05:00")
    upr(klient_pustoj)
    assert peredat(klient_pustoj, oid).status_code == 303 and peredat(klient_pustoj, s_korotkim).status_code == 303
    z = zadacha(baza, oid)
    assert (z["komu"], z["status"], z["srok"], z["peredal"]) == ("administrator", "otkryta", srok, "управляющий")
    k = zadacha(baza, s_korotkim)
    assert (k["status"], k["srok_polnyj"]) == ("korotkij_opublikovan", "2026-12-04T23:59:59+05:00")
    adm(klient_pustoj)
    t = klient_pustoj.get("/spisok").text
    # опубликован короткий ответ - в «Идёт разбор — нужен полный ответ», не среди обычных задач
    assert stroki_ids(t, "ot-upravlyayushchego") == [oid] and stroki_ids(t, "idet-razbor") == [s_korotkim]
    assert 'id="spisok-novye"' not in t                                           # в «Новых» не дублируется


def test_04_kommentarij_neobyazatelen_dlina_ogranichena(klient_pustoj, okruzhenie):
    """Комментарий управляющего администратору необязателен; длиннее 1000 - отказ."""
    baza = okruzhenie["baza"]
    oid = opublikovannyj(baza, tekst="Без комментария")
    upr(klient_pustoj)
    r = peredat(klient_pustoj, oid, "я" * 1001)
    assert r.status_code == 400 and "Комментарий длиннее 1000 знаков" in r.text
    z = zadacha(baza, oid)
    assert (z["status"], z["peredal"], z["zakryto"]) == ("otvechena", None, RANEE)
    assert peredat(klient_pustoj, oid, "   ").status_code == 303                     # без комментария - можно
    z = zadacha(baza, oid)
    assert (z["status"], z["peredal"], z["peredano_kommentarij"]) == ("otkryta", "управляющий", "")
    assert "Комментарий: нет" in klient_pustoj.get(f"/otzyv/{oid}").text


def test_05_peredat_chuzhoe_i_administratorom_nelzya(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    chuzhoj = opublikovannyj(baza, tekst="Чужой опубликованный", klinika_id=KLINIKA_B)
    svoj = opublikovannyj(baza, tekst="Свой опубликованный")
    upr(klient_pustoj)
    assert peredat(klient_pustoj, chuzhoj).status_code == 404
    adm(klient_pustoj)
    assert peredat(klient_pustoj, svoj).status_code == 403
    assert zadacha(baza, chuzhoj)["status"] == zadacha(baza, svoj)["status"] == "otvechena"


def test_06_administratoru_formy_upravlyayushchego_ne_vidny(klient_pustoj, okruzhenie):
    oid = opublikovannyj(okruzhenie["baza"], tekst="Опубликованный для администратора")
    adm(klient_pustoj)
    r = klient_pustoj.get(f"/otzyv/{oid}")
    assert r.status_code == 200 and "/upravlyayushchij/otzyv/" not in r.text and "Передать администратору" not in r.text


# ---------- «Управляющий тоже видит» у администратора убрана ----------

def test_07_net_metki_upravlyayushchij_vidit(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="С копией КОП", kopiya_upr='["grubost", "rukovodstvo"]', srok="2026-12-02T23:59:59+05:00")
    adm(klient_pustoj)
    assert "Управляющий тоже видит" not in klient_pustoj.get("/spisok").text
    assert "Управляющий тоже видит" not in klient_pustoj.get(f"/otzyv/{oid}").text
    assert "Управляющий тоже видит" not in klient_pustoj.get("/spisok/vse").text
    upr(klient_pustoj)                                              # у управляющего копия осталась: «На разбор» и бейджи
    assert oid not in stroki_ids(klient_pustoj.get("/upravlyayushchij").text, "na-razbor")   # до публикации
    adm(klient_pustoj)
    assert klient_pustoj.post(f"/otzyv/{oid}/opublikoval").status_code == 303
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert oid in stroki_ids(t, "na-razbor")
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT kopiya_upr FROM razbor WHERE otzyv_id = ?", (oid,)).fetchone()[0] == '["grubost", "rukovodstvo"]'


# ---------- «Просмотреть все» у администратора ----------

def _vydacha(baza) -> tuple:
    with closing(sqlite3.connect(str(baza))) as conn:
        return (conn.execute("SELECT klinika_id, den, avto, eshche FROM vydacha_den ORDER BY klinika_id, den").fetchall(),
                conn.execute("SELECT otzyv_id, vydano_den FROM zadachi ORDER BY otzyv_id").fetchall())


def test_08_prosmotret_vse_administratora(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    novyj = dobavit_zadachu(baza, tekst="НОВЫЙ", srok="2026-12-02T23:59:59+05:00")
    prosr = dobavit_zadachu(baza, tekst="ПРОСРОЧЕН", data="2026-11-28", srok="2026-11-30T23:59:59+05:00")
    ot_upr = dobavit_zadachu(baza, tekst="ОТ УПРАВЛЯЮЩЕГО", peredal="управляющий", peredano_kogda=RANEE,
                             peredano_kommentarij="Позвоните", srok="2026-12-02T23:59:59+05:00")
    starye = [dobavit_zadachu(baza, tekst=f"СТАРЫЙ {i}", staryj=1, novyj=0, data=f"2026-10-{i + 1:02d}") for i in range(20)]
    # не задачи администратора: передана управляющему, закрыта, опасный у управляющего, чужая клиника
    ne_te = [dobavit_zadachu(baza, tekst="ПЕРЕДАНА", status="peredana", peredal="администратор", peredano_kogda=RANEE),
             opublikovannyj(baza, tekst="ЗАКРЫТА"),
             dobavit_zadachu(baza, tekst="ОПАСНЫЙ", komu="upravlyayushchij"),
             dobavit_zadachu(baza, tekst="ЧУЖОЙ", klinika_id=KLINIKA_B)]
    adm(klient_pustoj)
    do = _vydacha(baza)
    r = klient_pustoj.get("/spisok/vse")
    assert r.status_code == 200
    assert _vydacha(baza) == do == ([], do[1])                                 # просмотр - не выдача: vydacha_den пуст
    t = r.text
    # три выпадающих списка «Переданы управляющим» -> «Плохие» -> «Хорошие», свёрнуты
    ids = stroki_ids(t, "ot-upravlyayushchego") + stroki_ids(t, "plohie")
    assert len(ids) == 23 > 15 and "<h1>Все задачи (23)</h1>" in t                # без лимита 15
    assert set(ids) == {novyj, prosr, ot_upr, *starye} and not set(ids) & set(ne_te)
    assert stroki_ids(t, "ot-upravlyayushchego") == [ot_upr] and schet(t, "ot-upravlyayushchego") == 1
    assert stroki_ids(t, "plohie")[:2] == [prosr, novyj] and schet(t, "plohie") == 22    # красное сверху, затем новые
    assert 'id="spisok-horoshie"' not in t                    # пустая группа не показывается
    poz = [t.index(f'id="spisok-{k}"') for k in ("ot-upravlyayushchego", "plohie")]
    assert poz == sorted(poz)
    assert "<details open" not in t and "Управляющий тоже видит" not in t
    # после обычного списка (выдача 5 старых) просмотр всех счётчик не меняет
    spisok = klient_pustoj.get("/spisok").text
    assert 'href="/spisok/vse">Посмотреть все задачи</a>' in spisok
    assert spisok.index("Взять ещё") < spisok.index("Посмотреть все задачи")
    posle_spiska = _vydacha(baza)
    assert posle_spiska[0][0][2:] == (5, 0)
    klient_pustoj.get("/spisok/vse")
    assert _vydacha(baza) == posle_spiska
    assert "Взять ещё 5" in klient_pustoj.get("/spisok").text  # одна строка «Старых без ответа: N», кнопка «Взять ещё 5» (было «Сегодня взято 5 из 15»)


def test_09_prosmotret_vse_bez_staryh_i_prava(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, tekst="ЕДИНСТВЕННЫЙ", srok="2026-12-02T23:59:59+05:00")
    adm(klient_pustoj)
    t = klient_pustoj.get("/spisok").text
    assert 'href="/spisok/vse"' in t                                           # ссылка есть и без блока старых
    upr(klient_pustoj)
    assert klient_pustoj.get("/spisok/vse").status_code == 403


# ---------- «Просмотреть все» у управляющего ----------

def test_10_prosmotret_vse_upravlyayushchego(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    ushel_davno = dobavit_zadachu(baza, tekst="УШЁЛ ПОЛГОДА НАЗАД", data="2026-06-01", novyj=0, staryj=1, ushel=1, zvezd=1)
    horoshij = dobavit_zadachu(baza, tekst="ХОРОШИЙ ПОЛГОДА НАЗАД", data="2026-06-02", novyj=0, staryj=1, put="хороший",
                               zvezd=5, status="otvechena", opublikovano_kogda=RANEE)
    svezhij = dobavit_zadachu(baza, tekst="СВЕЖИЙ", srok="2026-12-02T23:59:59+05:00")
    starshe_goda = dobavit_zadachu(baza, tekst="СТАРШЕ ГОДА", data="2025-10-01", novyj=0, staryj=1)
    chuzhoj = dobavit_zadachu(baza, tekst="ЧУЖОЙ", klinika_id=KLINIKA_B)
    upr(klient_pustoj)
    ekran = klient_pustoj.get("/upravlyayushchij").text
    assert "Посмотреть все отзывы" not in ekran and 'href="/upravlyayushchij/vse"' in ekran    # в меню
    assert ushel_davno not in stroki_ids(ekran, "zhaloby")                    # на дашборде - период «месяц»
    r = klient_pustoj.get("/upravlyayushchij/vse", params={"period": "vse"})
    assert r.status_code == 200
    t = r.text
    # «Требует вашего внимания», «Чего не хватает пациентам», «Кто уходит» здесь лишние:
    # блоков дашборда нет, один раскрытый список; «за всё время» - правда за всё время (как у
    # администратора), отзыв старше года тоже виден
    for kod in ("vnimanie", "otvetit", "razobrat", "nehvatka", "ushli", "zhaloby", "na-razbor", "rukovodstvu"):
        assert f'id="spisok-{kod}"' not in t, kod
    vse = stroki_ids(t, "vse")
    assert set(vse) == {ushel_davno, horoshij, svezhij, starshe_goda} and chuzhoj not in vse
    # части и группы - выпадающие, свёрнуты по умолчанию
    assert "найдено: 4</p>" in t and "<details" in razdel(t, "vse") and "<details open" not in razdel(t, "vse")
    karta = klient_pustoj.get(f"/otzyv/{horoshij}").text                       # из любой строки - карточка с передачей
    assert f'action="/upravlyayushchij/otzyv/{horoshij}/peredat"' in karta
    adm(klient_pustoj)
    assert klient_pustoj.get("/upravlyayushchij/vse").status_code == 403


# ---------- «Опубликовал» снимает задачу; «На разбор» - четыре причины ----------

def test_11_na_razbor_chetyre_prichiny_bez_predlozhenij(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    opas = dobavit_zadachu(baza, tekst="ОПАСНЫЙ ОПУБ", komu="upravlyayushchij", kopiya_upr='["opasnyj"]',
                           opasnyj='["vred"]', status="otvechena", opublikovano_kogda=RANEE)
    ruk = dobavit_zadachu(baza, tekst="К РУКОВОДСТВУ", kopiya_upr='["rukovodstvo"]', status="otvechena", opublikovano_kogda=RANEE)
    grub = dobavit_zadachu(baza, tekst="ГРУБОСТЬ", kopiya_upr='["grubost"]', status="otvechena", opublikovano_kogda=RANEE)
    lech = dobavit_zadachu(baza, tekst="ЛЕЧЕНИЕ", kopiya_upr='["lechenie"]', status="otvechena", opublikovano_kogda=RANEE)
    pred = dobavit_zadachu(baza, tekst="ПРЕДЛОЖЕНИЕ", kopiya_upr='["predlozhenie"]', predlozhenie=1,
                           status="otvechena", opublikovano_kogda=RANEE)
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert set(stroki_ids(t, "na-razbor")) == {opas, ruk, grub, lech} and schet(t, "na-razbor") == 4
    assert pred not in stroki_ids(t, "na-razbor")
    assert "Причина: Опасный отзыв" in klient_pustoj.get(f"/otzyv/{opas}").text
    assert "Причина: Просят руководство" in klient_pustoj.get(f"/otzyv/{ruk}").text
    assert "/prosmotreno" not in klient_pustoj.get(f"/otzyv/{pred}").text
    for oid in (opas, ruk):
        assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": "ок"}).status_code == 303
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{pred}/razobral", data={"zametka": "x"}).status_code == 400
    t = klient_pustoj.get("/upravlyayushchij").text
    assert set(stroki_ids(t, "na-razbor")) == {grub, lech, opas, ruk} and schet(t, "na-razbor") == 2   # двое в «Разобрано»


def test_12_opublikoval_snimaet_zadachu_a_razbor_visit(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    grub = dobavit_zadachu(baza, tekst="ГРУБОСТЬ ОТКРЫТА", kopiya_upr='["grubost"]', srok="2026-12-02T23:59:59+05:00")
    opas = dobavit_zadachu(baza, tekst="ОПАСНЫЙ ОТКРЫТ", komu="upravlyayushchij", kopiya_upr='["opasnyj"]')
    adm(klient_pustoj)
    assert klient_pustoj.post(f"/otzyv/{grub}/opublikoval").status_code == 303
    assert zadacha(baza, grub)["status"] == "otvechena"
    assert "ГРУБОСТЬ ОТКРЫТА" not in klient_pustoj.get("/spisok").text and \
        "ГРУБОСТЬ ОТКРЫТА" not in klient_pustoj.get("/spisok/vse").text      # у администратора задачи больше нет
    upr(klient_pustoj)
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{opas}/opublikoval").status_code == 303
    assert zadacha(baza, opas)["status"] == "otvechena"
    t = klient_pustoj.get("/upravlyayushchij").text
    assert opas not in stroki_ids(t, "vnimanie")                                # у управляющего задача тоже снята
    # на проверке до «Разобрал» - только ответ администратора; свой ответ управляющий не проверяет
    assert set(stroki_ids(t, "na-razbor")) == {grub} and schet(t, "na-razbor") == 1
    klient_pustoj.post(f"/upravlyayushchij/otzyv/{grub}/razobral")
    assert schet(klient_pustoj.get("/upravlyayushchij").text, "na-razbor") == 0
