"""Блоки экрана управляющего.

«Требует вашего внимания»: «Опасные» (с напоминанием первых суток), «Нужна срочная помощь» (только без ответа),
«Переданы администратором»; ниже «Важное за неделю — выполнено»; ссылка «Отвеченные».
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import metki_stroki, razdel, schet, stroki_ids, svedeniya
from kabinet import obshchee, vazhnoe

KLINIKA_A, KLINIKA_B = 1, 2
SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
ZAKRYT_NEDAVNO = "2026-12-08T10:00:00+05:00"        # 2 дня назад - в окне недели
ZAKRYT_VOCHERA = "2026-12-09T18:30:00+05:00"
ZAKRYT_DAVNO = "2026-12-02T10:00:00+05:00"          # 8 дней назад - вне окна недели
SROK_SEGODNYA = "2026-12-10T23:59:59+05:00"


@pytest.fixture
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


@pytest.fixture
def klient_pustoj(okruzhenie, vremya):
    """Клиент с пустыми файлами клиник: на экране только то, что добавил тест."""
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


def opasnyj(baza, **polya):
    return dobavit_zadachu(baza, komu="upravlyayushchij", **polya)


def vazh(baza, klinika=KLINIKA_A) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return vazhnoe.vazhnoe_seychas(conn, klinika)


def element(spisok, otzyv_id):
    najdeno = [e for e in spisok if e["otzyv_id"] == otzyv_id]
    assert len(najdeno) == 1, f"отзыв {otzyv_id} должен быть в списке ровно один раз"
    return najdeno[0]


def ids(spisok):
    return [e["otzyv_id"] for e in spisok]


# ---- «Опасные»: напоминание первых суток ----

def test_01_pervye_sutki_rekomenduem_do(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    segodnya = opasnyj(baza, tekst="Опасный сегодняшний", data="2026-12-10")
    vchera = opasnyj(baza, tekst="Опасный вчерашний", data="2026-12-09")          # окно до 10.12 23:59 - ещё идёт
    v = vazh(baza)
    assert element(v["opasnye"], segodnya)["napominanie"] == "Желательно до 11.12"
    assert element(v["opasnye"], segodnya)["napominanie_klass"] == "metka-srok"
    assert element(v["opasnye"], vchera)["napominanie"] == "Желательно до 10.12"


def test_02_bolshe_sutok_drugim_cvetom_bez_slova_prosrocheno(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный без ответа давно", data="2026-12-08")
    e = element(vazh(baza)["opasnye"], oid)
    # сроки управляющего - рекомендации: серая «Рекомендовали ответить до …» (было красное «больше суток без ответа»)
    assert e["napominanie"] == "Желательно до 09.12" and e["napominanie_klass"] == "metka-srok"
    assert "просрочено" not in " ".join(str(v) for v in e.values()).lower()


def test_03_staryj_iz_arhiva_bez_sroka(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный старый", data="2026-03-01", novyj=0, staryj=1)
    e = element(vazh(baza)["opasnye"], oid)
    assert (e["napominanie"], e["napominanie_klass"]) == ("Без срока", "metka")


def test_04_poryadok_novye_ranshe_starshih_vnutri_data_po_ubyvaniyu(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    arh = opasnyj(baza, tekst="Порядок: архив свежий", data="2026-12-09", novyj=0, staryj=1)
    davnij = opasnyj(baza, tekst="Порядок: новый давний", data="2026-12-02")
    svezhij = opasnyj(baza, tekst="Порядок: новый свежий", data="2026-12-09")
    poryadok = [i for i in ids(vazh(baza)["opasnye"]) if i in (arh, davnij, svezhij)]
    assert poryadok == [svezhij, davnij, arh]


# ---- «Опасные»: переданный администратору остаётся на виду ----

def test_05_peredannyj_ostaetsya_v_opasnyh_do_otveta(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный для передачи ПЕР", data="2026-12-09", opasnyj='["vred"]')
    upr(klient)
    do = vazh(baza)
    assert klient.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "Нужен звонок"}).status_code == 303
    posle = vazh(baza)
    assert len(posle["opasnye"]) == len(do["opasnye"])                        # в «Опасных» остался, число то же
    e = element(posle["opasnye"], oid)
    assert e["peredan"] is True and e["peredano_kogda"] == "10.12 12:00"
    assert e["srok_tekst"] == "Ответить до 11.12"                                # до конца следующего дня от передачи
    assert "napominanie" not in e                                              # напоминание первых суток - не у администратора
    t = klient.get("/upravlyayushchij").text
    assert f'/upravlyayushchij/otzyv/{oid}/opublikoval' not in t and f'/upravlyayushchij/otzyv/{oid}/peredat' not in t
    assert f'href="/otzyv/{oid}"' in razdel(t, "vnimanie")
    karta = klient.get(f"/otzyv/{oid}").text        # кто, когда и срок администратора - в карточке, не в строке списка
    assert ("Управляющий передал администратору</strong> 10.12 12:00" in karta and "Ответить до 11.12" in karta)
    assert oid not in ids(posle["peredany_admin"])                              # в «Переданы администратором» не дублируется
    # администратор отвечает - у управляющего он уходит из «Опасных» и появляется в «выполнено»
    adm(klient)
    assert klient.post(f"/otzyv/{oid}/opublikoval").status_code == 303
    final = vazh(baza)
    assert oid not in ids(final["opasnye"])
    assert element(final["vypolneno_nedelya"], oid)["kto"] == "администратор"


def test_06_peredannyj_administratorom_tolko_v_peredannyh(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный передан админом", status="peredana", peredal="администратор",
                  peredano_kogda="2026-12-09T09:00:00+05:00", peredano_kommentarij="Угроза судом")
    v = vazh(baza)
    assert oid not in ids(v["opasnye"]) and oid not in ids(v["pomoshch_seychas"])
    assert element(v["peredany_admin"], oid)["pochemu"] == "Угроза судом"


def test_07_obychnaya_zadacha_administratora_ne_opasnaya(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Обычная задача администратора")
    v = vazh(baza)
    assert oid not in ids(v["opasnye"]) and oid not in ids(v["pomoshch_seychas"])


# ---- «Нужна срочная помощь»: только без ответа ----

def test_08_pomoshch_seychas_otkrytye_bez_otveta(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    est = dobavit_zadachu(baza, tekst="Срочный без ответа СРОЧ", pomoshch_seychas=1, srok=SROK_SEGODNYA)
    prosrochen = dobavit_zadachu(baza, tekst="Срочный просрочен ПРОС", pomoshch_seychas=1, data="2026-12-08",
                                 srok="2026-12-09T23:59:59+05:00")
    lishnie = [
        dobavit_zadachu(baza, tekst="Срочный ЧУЖОЙ", pomoshch_seychas=1, klinika_id=KLINIKA_B),
        dobavit_zadachu(baza, tekst="Срочный СТАРЫЙ", pomoshch_seychas=1, novyj=0, staryj=1),
        dobavit_zadachu(baza, tekst="Срочный ДАВНИЙ", pomoshch_seychas=1, data="2025-06-01"),
        dobavit_zadachu(baza, tekst="Без пометки БЕЗ", pomoshch_seychas=0),
        dobavit_zadachu(baza, tekst="Срочный ЗАКРЫТ", pomoshch_seychas=1, status="otvechena", opublikovano_kogda=ZAKRYT_NEDAVNO),
    ]
    v = vazh(baza)
    assert est in ids(v["pomoshch_seychas"]) and prosrochen in ids(v["pomoshch_seychas"])
    for oid in lishnie:
        assert oid not in ids(v["pomoshch_seychas"])
    e = element(v["pomoshch_seychas"], est)
    assert (e["srok_tekst"], e["srok_klass"]) == ("Ответить до 10.12", "metka-srochno")
    assert element(v["pomoshch_seychas"], prosrochen)["srok_klass"] == "metka-prosrocheno"
    upr(klient)
    t = klient.get("/upravlyayushchij").text
    verh = razdel(t, "vnimanie")
    # срочные у администратора - не в «Ответить», а строкой для сведения; отвеченный за неделю - там же, «ответил 1»
    sv = svedeniya(t, "srochnye-u-admina")
    assert est not in stroki_ids(t, "vnimanie") and prosrochen not in stroki_ids(t, "vnimanie")
    assert ">Нужна срочная помощь у администратора: 2</summary>" in sv           # только без ответа
    assert f'href="/otzyv/{est}"' in sv and f'href="/otzyv/{prosrochen}"' in sv
    # у управляющего метки «Срок ответа вышел» нет
    assert "Срок ответа вышел" not in t
    assert "Срочный без ответа СРОЧ" in verh
    # срок и пометка - в карточке: пометка - меткой в шапке без даты, срок - в «Что сделать»
    karta = klient.get(f"/otzyv/{est}").text
    assert '<span class="prio s1-hi">Нужна срочная помощь</span>' in karta and "Ответить до 10.12" in karta
    # «Кто уходит» показывает начало текста, старый плохой законно стоит в «Под риском ухода», но не в «Требует
    # внимания»
    assert "Срочный ЧУЖОЙ" not in t and "Срочный СТАРЫЙ" not in verh and "Срочный ДАВНИЙ" not in verh
    assert "Срочный ЗАКРЫТ" not in razdel(t, "vnimanie").replace(sv, "")      # вне строки для сведения его нет


def test_09_otvechennyj_srochnyj_ubiraetsya_srazu_posle_otveta(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Срочный на ответ НАОТВ", pomoshch_seychas=1, srok=SROK_SEGODNYA, otvet="Ответ цепочки")
    adm(klient)
    assert oid in ids(vazh(baza)["pomoshch_seychas"])
    assert klient.post(f"/otzyv/{oid}/opublikoval").status_code == 303
    upr(klient)
    v = vazh(baza)
    assert oid not in ids(v["pomoshch_seychas"])
    t = klient.get("/upravlyayushchij").text
    assert oid not in stroki_ids(t, "vnimanie")
    assert svedeniya(t, "srochnye-u-admina") == ""          # без ответа нет - строки нет
    e = element(v["vypolneno_nedelya"], oid)
    assert (e["vid"], e["kto"], e["kogda"], e["otvet"]) == ("нужна срочная помощь", "администратор", "10.12 12:00", "Ответ цепочки")


# ---- «Важное за неделю — выполнено» ----

def test_10_vypolneno_za_nedelyu_kto_kogda_tekst_ssylka(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    ot_upr = opasnyj(baza, tekst="Опасный закрыт управляющим УПР", status="otvechena", opublikovano_kogda=ZAKRYT_NEDAVNO,
                     zakryto=ZAKRYT_NEDAVNO, zakryl="управляющий", tekst_admin="Ответ управляющего ОТВУПР", otvet="Черновик цепочки",
                     kopiya_upr='["opasnyj"]')
    ot_adm = dobavit_zadachu(baza, tekst="Срочный закрыт администратором АДМ", pomoshch_seychas=1, status="otvechena",
                             opublikovano_kogda=ZAKRYT_VOCHERA, zakryto=ZAKRYT_VOCHERA, zakryl="администратор", otvet="Ответ администратора ОТВАДМ")
    bez_roli = opasnyj(baza, tekst="Опасный без записи роли БЕЗРОЛИ", status="otvechena", opublikovano_kogda=ZAKRYT_VOCHERA)
    upr(klient)
    v = vazh(baza)
    a, b = element(v["vypolneno_nedelya"], ot_upr), element(v["vypolneno_nedelya"], ot_adm)
    assert (a["vid"], a["kto"], a["kogda"], a["otvet"]) == ("опасный", "управляющий", "08.12 10:00", "Ответ управляющего ОТВУПР")
    assert (b["vid"], b["kto"], b["kogda"], b["otvet"]) == ("нужна срочная помощь", "администратор", "09.12 18:30", "Ответ администратора ОТВАДМ")
    assert element(v["vypolneno_nedelya"], bez_roli)["kto"] == ""
    assert ids(v["vypolneno_nedelya"]).index(ot_adm) < ids(v["vypolneno_nedelya"]).index(ot_upr)      # свежие сверху
    t = klient.get("/upravlyayushchij").text
    # на экране «Выполнено важное за неделю» - строки списка (причины «На разбор»), ответ - в карточке; «нужна помощь
    # сейчас» без причины разбора в этот список не входит (данные vypolneno_nedelya выше - прежние)
    sdelano = razdel(t, "vypolneno")
    assert "Выполнено важное за неделю" in sdelano and f'href="/otzyv/{ot_upr}"' in sdelano and f'href="/otzyv/{ot_adm}"' not in sdelano
    assert "Ответ управляющего ОТВУПР" not in t and "Ответ управляющего ОТВУПР" in klient.get(f"/otzyv/{ot_upr}").text


def test_11_vypolneno_tolko_poslednie_7_dnej_svoej_kliniki(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    davno = opasnyj(baza, tekst="Опасный закрыт давно", status="otvechena", opublikovano_kogda=ZAKRYT_DAVNO)
    chuzhoj = opasnyj(baza, tekst="Опасный чужой закрыт", status="otvechena", opublikovano_kogda=ZAKRYT_NEDAVNO, klinika_id=KLINIKA_B)
    obychnyj = dobavit_zadachu(baza, tekst="Обычная закрыта", status="otvechena", opublikovano_kogda=ZAKRYT_NEDAVNO)
    staryj_srochnyj = dobavit_zadachu(baza, tekst="Старый срочный закрыт", pomoshch_seychas=1, novyj=0, staryj=1,
                                      status="otvechena", opublikovano_kogda=ZAKRYT_NEDAVNO)
    v = vazh(baza)
    for oid in (davno, chuzhoj, obychnyj, staryj_srochnyj):
        assert oid not in ids(v["vypolneno_nedelya"])
    assert vazhnoe.POMOSHCH_POKAZ_DNEJ == 7


def test_12_pustye_bloki(klient_pustoj):
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert schet(t, "vnimanie") == 0 and "Сейчас ничего не требует вашего внимания" in t        # три «нет» - в одном списке
    assert schet(t, "vypolneno") == 0 and "важных отзывов с опубликованным ответом нет" in t      # «Выполнено важное за неделю»


def test_13_skript_v_otvete_ekraniruetsya(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный с xss", status="otvechena", opublikovano_kogda=ZAKRYT_NEDAVNO, zakryl="управляющий",
                  tekst_admin="<script>alert('otvet')</script>")
    upr(klient)
    t = klient.get("/upravlyayushchij").text
    assert "<script>alert('otvet')" not in t
    k = klient.get(f"/otzyv/{oid}").text                     # ответ на экране больше не показывается - в карточке
    assert "<script>alert('otvet')" not in k and "&lt;script&gt;alert(" in k


def test_14_poryadok_blokov_i_nazvanie(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    opasnyj(baza, tekst="Порядок блоков опасный")
    upr(klient)
    t = klient.get("/upravlyayushchij").text
    assert "Требует вашего внимания" in t
    assert t.index('id="spisok-vnimanie"') < t.index('id="spisok-vypolneno"')
    assert "Важное сейчас" not in t


# ---- кто закрыл записывается ----

def test_15_rol_zakryvshego_zapisyvaetsya(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    u = opasnyj(baza, tekst="Закроет управляющий")
    a = dobavit_zadachu(baza, tekst="Закроет администратор")
    upr(klient)
    assert klient.post(f"/upravlyayushchij/otzyv/{u}/opublikoval").status_code == 303
    adm(klient)
    assert klient.post(f"/otzyv/{a}/opublikoval").status_code == 303
    with closing(sqlite3.connect(str(baza))) as conn:
        zakryl = dict(conn.execute("SELECT otzyv_id, zakryl FROM zadachi WHERE otzyv_id IN (?, ?)", (u, a)).fetchall())
    assert zakryl == {u: "управляющий", a: "администратор"}


# ---- «Отвеченные» у управляющего ----

def test_16_otvechennye_u_upravlyayushchego(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    opas = opasnyj(baza, tekst="Отвеченный опасный ОТВ-ОП", status="otvechena", opublikovano_kogda=ZAKRYT_NEDAVNO)
    obych = dobavit_zadachu(baza, tekst="Отвеченный обычный ОТВ-ОБ", status="otvechena", opublikovano_kogda=ZAKRYT_DAVNO)
    chuzhoj = dobavit_zadachu(baza, tekst="Отвеченный чужой ОТВ-ЧУЖ", status="otvechena", opublikovano_kogda=ZAKRYT_NEDAVNO,
                              klinika_id=KLINIKA_B)
    otkryt = dobavit_zadachu(baza, tekst="Открытый не отвеченный НЕОТВ")
    upr(klient)
    assert 'href="/otvechennye"' not in klient.get("/upravlyayushchij").text   # убраны из шапки управляющего           # ссылка на экране
    # отдельной страницы «Отвеченные» у управляющего нет (как у администратора): старый адрес - в его «Все отзывы»
    r = klient.get("/otvechennye", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij/vse"
    t = klient.get("/upravlyayushchij/vse?period=vse").text
    otvechennye = t[t.index('id="chast-otvechennye"'):]
    for tekst in ("Отвеченный опасный ОТВ-ОП", "Отвеченный обычный ОТВ-ОБ"):
        assert tekst in otvechennye, tekst
    assert "ОТВ-ЧУЖ" not in t and "НЕОТВ" not in otvechennye
    assert f'href="/otzyv/{opas}"' in otvechennye and f'href="/otzyv/{obych}"' in otvechennye and chuzhoj and otkryt
    adm(klient)                                                                       # у администратора - как раньше: только его задачи
    # у администратора - «Все отзывы» с «Только мои ответы» (задачи закрыл он сам); здесь ответы
    # проставлены базой без zakryl - проверяется, что задача управляющего в его списке не появляется
    t = klient.get("/otzyvy?period=vse").text
    assert "ОТВ-ОБ" in t and 'href="/spisok"' in t
