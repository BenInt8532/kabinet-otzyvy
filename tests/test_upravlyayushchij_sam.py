"""Управляющий может всё сам.

A - хозяин задачи: опасный, грубость, «к руководству» - управляющий (у задач управляющего срока нет; было «срок
обычный»); лечение, предложение и остальное - администратор. B - управляющий правит, копирует, публикует сам. C - сразу
видны только его задачи. D - массовая передача с общим комментарием, метка
«Передан администратору», повтор не дублирует задачу. E - учёт жалоб по сотрудникам.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, stroki_ids
from kabinet import importer, obshchee, sroki

KLINIKA_A, KLINIKA_B = 1, 2
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
SROK_OBYCHNYJ = sroki.konec_dnya(date(2026, 11, 29))      # отзыв от 28.11: до конца следующего дня
SROK_PEREDACHI = sroki.konec_dnya(date(2026, 12, 2))


def _zapis(tekst, temy=(), **dop):
    z = {"data": "2026-11-28", "zvezd": "2", "tekst": tekst, "put": "плохой", "komu": "координатор",
         "srok": "до конца следующего дня", "temy": list(temy), "otvet": "Черновик цепочки"}
    z.update(dop)
    return z


ZAPISI = [
    _zapis("ГРУБ администратор нагрубила на входе", ["grubost"]),
    _zapis("РУК Прошу разобраться с вашим сотрудником, долго ждали", ["ozhidanie"]),
    _zapis("ЛЕЧ неправильно поставили диагноз", ["diagnoz"]),
    _zapis("ПРЕД поставьте кулер в холле", ["ozhidanie"], razbor={"predlozhenie": True}),
    _zapis("ОПАС после лечения угрожаю судом", ["kachestvo"], komu="УПРАВЛЯЮЩИЙ — опасный", opasnyj=["ugroza"]),
    _zapis("ОБЫЧ долго ждали приёма", ["ozhidanie"]),
]


@pytest.fixture
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


@pytest.fixture
def klient_sam(okruzhenie, vremya):
    """Клинике А - шесть записей цепочки (A-C), клинике Б - пусто; импорт при старте приложения."""
    papka = okruzhenie["papka"]
    fajl_a, fajl_b = papka / "upr-a.jsonl", papka / "upr-b.jsonl"
    fajl_a.write_text("\n".join(json.dumps(z, ensure_ascii=False) for z in ZAPISI), encoding="utf-8")
    fajl_b.write_text("", encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"], konfig[1]["istochnik"] = str(fajl_a), str(fajl_b)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c


def stroka(baza, metka) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute(
            "SELECT o.id AS otzyv_id, r.komu AS razbor_komu, r.kopiya_upr, z.* "
            "FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id JOIN zadachi z ON z.otzyv_id = o.id "
            "WHERE o.tekst LIKE ?", (metka + " %",)).fetchone())


def ids(baza) -> dict:
    return {m: stroka(baza, m)["otzyv_id"] for m in ("ГРУБ", "РУК", "ЛЕЧ", "ПРЕД", "ОПАС", "ОБЫЧ")}


def upr(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "управляющий", PAROL_UPRAV).status_code == 303


def adm(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


def zadachi_otzyva(baza, otzyv_id) -> list[dict]:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (otzyv_id,))]


# ---------- A. Деление ----------

def test_01_tracer_grubost_i_rukovodstvo_u_upravlyayushchego(klient_sam, okruzhenie):
    """Tracer: импорт -> хозяин задачи -> срок -> «Требует вашего внимания» -> карточка с подписью -> администратор не видит."""
    baza = okruzhenie["baza"]
    i = ids(baza)
    hozyaeva = {m: stroka(baza, m)["komu"] for m in i}
    assert hozyaeva == {"ГРУБ": "upravlyayushchij", "РУК": "upravlyayushchij", "ОПАС": "upravlyayushchij",
                        "ЛЕЧ": "administrator", "ПРЕД": "administrator", "ОБЫЧ": "administrator"}
    for m in ("ГРУБ", "РУК"):                    # задачам управляющего сроков нет; маршрут цепочки прежний
        s = stroka(baza, m)
        assert s["srok"] is None and s["srok_polnyj"] is None and s["razbor_komu"] == "administrator", m
    assert stroka(baza, "ОПАС")["srok"] is None                 # опасный - как раньше, без срока
    assert sroki.iz_iso(stroka(baza, "ОБЫЧ")["srok"]) == SROK_OBYCHNYJ

    upr(klient_sam)
    t = klient_sam.get("/upravlyayushchij").text
    # число блока - три части; часть «Ответить» - ровно эти три
    assert set(stroki_ids(t, "vnimanie")) == {i["ГРУБ"], i["РУК"], i["ОПАС"]} and schet(t, "otvetit") == 3
    assert schet(t, "vnimanie") == 3 + schet(t, "razobrat") + schet(t, "prosrocheno-admin")
    karta = klient_sam.get(f"/otzyv/{i['ГРУБ']}").text
    assert "Задача у вас: Грубость" in karta
    assert "Без срока" in karta and "Ответить до" not in karta and "Готовый короткий ответ" not in karta
    assert "Задача у вас: Просят руководство" in klient_sam.get(f"/otzyv/{i['РУК']}").text
    karta_op = klient_sam.get(f"/otzyv/{i['ОПАС']}").text
    assert "Задача у вас: Опасный отзыв" in karta_op and "Готовый короткий ответ" not in karta_op
    assert "Задача у вас" not in klient_sam.get(f"/otzyv/{i['ЛЕЧ']}").text

    adm(klient_sam)
    spisok = klient_sam.get("/spisok/vse").text
    assert "ЛЕЧ " in spisok and "ПРЕД " in spisok and "ОБЫЧ " in spisok
    assert "ГРУБ " not in spisok and "РУК " not in spisok and "ОПАС " not in spisok
    # задача управляющего у администратора - карточка только для чтения
    karta = klient_sam.get(f"/otzyv/{i['ГРУБ']}").text
    assert "только просмотр" in karta and "data-izmenit" not in karta and f"/otzyv/{i['ГРУБ']}/opublikoval" not in karta


def test_02_hozyain_dlya_staroj_bazy_bez_peredannyh_i_zakrytyh(klient_sam, okruzhenie):
    """Уже импортированные задачи: открытые без передачи - пересчёт хозяина; переданные человеком и закрытые - нет."""
    baza = okruzhenie["baza"]
    grub = '["grubost"]'
    otkrytaya = dobavit_zadachu(baza, tekst="ОТКР", kopiya_upr=grub)
    korotkij = dobavit_zadachu(baza, tekst="КОРОТ", kopiya_upr='["rukovodstvo"]', status="korotkij_opublikovan")
    peredannaya = dobavit_zadachu(baza, tekst="ПЕРЕД", kopiya_upr=grub, peredal="управляющий",
                                  peredano_kogda="2026-11-30T10:00:00+05:00", peredano_kommentarij="ответьте")
    zakrytaya = dobavit_zadachu(baza, tekst="ЗАКР", kopiya_upr=grub, status="otvechena")
    lechenie = dobavit_zadachu(baza, tekst="ЛЕЧ", kopiya_upr='["lechenie", "predlozhenie"]')
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.row_factory = sqlite3.Row
        assert importer.prostavit_hozyaev(conn, KLINIKA_A) == 2
        assert importer.prostavit_hozyaev(conn, KLINIKA_A) == 0          # повторно ничего не меняет
    komu = {oid: zadachi_otzyva(baza, oid)[0]["komu"] for oid in (otkrytaya, korotkij, peredannaya, zakrytaya, lechenie)}
    assert komu == {otkrytaya: "upravlyayushchij", korotkij: "upravlyayushchij", peredannaya: "administrator",
                    zakrytaya: "administrator", lechenie: "administrator"}


def test_02v_v2d_grubost_u_upravlyayushchego_bez_sroka_i_bez_metki_sroka(klient_sam, okruzhenie, monkeypatch):
    """Управляющему сроки не ставятся - у грубости и «к руководству» срока нет, метки «Срок ответа вышел» нет и через
    неделю; пересчёт открытых задач снимает срок, оставшийся от прежнего правила."""
    from kabinet import metki
    baza = okruzhenie["baza"]
    for m in ("ГРУБ", "РУК"):
        s = stroka(baza, m)
        assert s["komu"] == "upravlyayushchij" and s["srok"] is None, m
        polya = {"status": s["status"], "staryj": s["staryj"], "novyj": 1, "komu": s["komu"], "srok": s["srok"],
                 "razbor_komu": s["razbor_komu"], "data": "2026-11-28"}
        cherez_nedelyu = datetime(2026, 12, 8, 12, 0, tzinfo=obshchee.TZ)
        assert not metki.bez_otveta(polya, cherez_nedelyu), m
        assert "Срок ответа вышел" not in [x["tekst"] for x in metki.metki_upravlyayushchego(polya, cherez_nedelyu)], m
    # старая база: у грубости остался срок по прежнему правилу - пересчёт его снимает
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("UPDATE zadachi SET srok = '2026-11-29T23:59:59+05:00' WHERE id = ?", (stroka(baza, "ГРУБ")["id"],))
    importer.importirovat_vse()
    assert stroka(baza, "ГРУБ")["srok"] is None
    upr(klient_sam)
    t = klient_sam.get(f"/otzyv/{stroka(baza, 'ГРУБ')['otzyv_id']}").text
    assert "Без срока" in t and "Срок ответа вышел" not in t


def test_03_peredannuyu_grubost_povtornyj_import_ne_vozvrashchaet(klient_sam, okruzhenie):
    """Управляющий передал грубость администратору: у задачи управляющего срока не было - срок от передачи, как у своего
    опасного; новый импорт маршрут и срок не трогает."""
    baza = okruzhenie["baza"]
    i = ids(baza)
    upr(klient_sam)
    assert klient_sam.post(f"/upravlyayushchij/otzyv/{i['ГРУБ']}/peredat", data={"kommentarij": "Ответьте сами"}).status_code == 303
    importer.importirovat_vse()
    s = stroka(baza, "ГРУБ")
    assert (s["komu"], s["peredal"], s["status"]) == ("administrator", "управляющий", "otkryta")
    assert sroki.iz_iso(s["srok"]) == SROK_PEREDACHI                  # срока у грубости не было - срок от передачи
    assert stroka(baza, "РУК")["srok"] is None                          # «к руководству» у управляющего - без срока


# ---------- B. Управляющий может всё сам ----------

def test_04_upravlyayushchij_pravit_i_publikuet_zadachu_administratora(klient_sam, okruzhenie):
    baza = okruzhenie["baza"]
    i = ids(baza)
    upr(klient_sam)
    karta = klient_sam.get(f"/otzyv/{i['ЛЕЧ']}").text
    assert f'action="/otzyv/{i["ЛЕЧ"]}/izmenit"' in karta and "data-izmenit" in karta and "data-kopirovat" in karta
    assert 'href="https://example.test/a"' in karta                     # «Открыть на площадке»
    assert f'action="/upravlyayushchij/otzyv/{i["ЛЕЧ"]}/opublikoval"' in karta
    r = klient_sam.post(f"/otzyv/{i['ЛЕЧ']}/izmenit", data={"tekst": "Ответ управляющего ЛЕЧ-ОТВ"})
    assert r.status_code == 303 and r.headers["location"] == f"/otzyv/{i['ЛЕЧ']}"
    assert "Ответ управляющего ЛЕЧ-ОТВ" in klient_sam.get(f"/otzyv/{i['ЛЕЧ']}").text
    assert "ЛЕЧ" not in razdel(klient_sam.get("/upravlyayushchij").text, "na-razbor")   # до публикации не на разборе
    assert klient_sam.post(f"/upravlyayushchij/otzyv/{i['ЛЕЧ']}/opublikoval").status_code == 303
    s = stroka(baza, "ЛЕЧ")
    assert (s["status"], s["zakryl"], s["komu"]) == ("otvechena", "управляющий", "administrator")
    # опубликовал сам управляющий - на проверку не идёт (проверяются только ответы администратора)
    assert i["ЛЕЧ"] not in stroki_ids(klient_sam.get("/upravlyayushchij").text, "na-razbor")
    assert "Управляющий: Отвечено" in klient_sam.get(f"/otzyv/{i['ЛЕЧ']}").text
    adm(klient_sam)
    assert "ЛЕЧ " not in klient_sam.get("/spisok/vse").text                                # у администратора задача снята


def test_05_upravlyayushchij_publikuet_svoyu_grubost(klient_sam, okruzhenie):
    baza = okruzhenie["baza"]
    i = ids(baza)
    upr(klient_sam)
    assert klient_sam.post(f"/otzyv/{i['ГРУБ']}/izmenit", data={"tekst": "Свой ответ ГРУБ"}).status_code == 303
    assert klient_sam.post(f"/upravlyayushchij/otzyv/{i['ГРУБ']}/opublikoval").status_code == 303
    assert stroka(baza, "ГРУБ")["status"] == "otvechena"
    t = klient_sam.get("/upravlyayushchij").text
    # свой ответ управляющий не проверяет - ни в «Ответить», ни в «Проверить»
    assert i["ГРУБ"] not in stroki_ids(t, "vnimanie") and i["ГРУБ"] not in stroki_ids(t, "na-razbor")


def test_06_pravka_upravlyayushchego_granicy(klient_sam, okruzhenie):
    baza = okruzhenie["baza"]
    i = ids(baza)
    chuzhoj = dobavit_zadachu(baza, klinika_id=KLINIKA_B, tekst="ЧУЖ")
    zakrytyj = dobavit_zadachu(baza, tekst="ЗАКР", status="otvechena")
    upr(klient_sam)
    assert klient_sam.post(f"/otzyv/{chuzhoj}/izmenit", data={"tekst": "x"}).status_code == 404
    assert klient_sam.post(f"/otzyv/{zakrytyj}/izmenit", data={"tekst": "x"}).status_code == 409
    assert klient_sam.post(f"/otzyv/{i['ЛЕЧ']}/izmenit", data={"tekst": ""}).status_code == 400
    assert "data-izmenit" not in klient_sam.get(f"/otzyv/{zakrytyj}").text
    adm(klient_sam)                                                     # администратор чужую (управляющего) задачу не правит
    assert klient_sam.post(f"/otzyv/{i['ГРУБ']}/izmenit", data={"tekst": "x"}).status_code == 404


# ---------- C. Задачи управляющего на дашборде ----------

def test_07_na_dashborde_tolko_ego_zadachi_ostalnoe_v_prosmotret_vse(klient_sam, okruzhenie):
    baza = okruzhenie["baza"]
    i = ids(baza)
    upr(klient_sam)
    t = klient_sam.get("/upravlyayushchij").text
    vnimanie = stroki_ids(t, "vnimanie")
    for m in ("ЛЕЧ", "ПРЕД", "ОБЫЧ"):
        assert i[m] not in vnimanie, m
    assert vnimanie.index(i["ОПАС"]) == 0                               # красное (опасный) выше
    vse = klient_sam.get("/upravlyayushchij/vse").text
    assert set(i.values()) <= set(stroki_ids(vse, "vse"))


# ---------- D. Массовая передача ----------

def test_08_massovaya_peredacha_s_obshchim_kommentariem(klient_sam, okruzhenie):
    baza = okruzhenie["baza"]
    i = ids(baza)
    upr(klient_sam)
    vse = klient_sam.get("/upravlyayushchij/vse").text
    assert 'action="/upravlyayushchij/peredat-neskolko"' in vse and 'id="forma-peredat"' in vse
    for m in i:                     # галочка у каждой строки, без JS (атрибут form); только в «Все отзывы»,
        assert vse.count(f'name="otzyv_id" value="{i[m]}" form="forma-peredat"') == 1, m        # один раз на отзыв
        assert f'name="otzyv_id" value="{i[m]}"' in razdel(vse, "vse"), m
    assert "У администратора" not in vse  # «У администратора» (было «Передан администратору»)
    assert 'name="otzyv_id"' not in klient_sam.get("/upravlyayushchij").text      # на дашборде галочек нет

    r = klient_sam.post("/upravlyayushchij/peredat-neskolko",
                        data={"otzyv_id": [str(i["ЛЕЧ"]), str(i["ОПАС"]), str(i["ГРУБ"]), str(i["ЛЕЧ"])],
                              "kommentarij": "Общий КОММ"})
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij/vse?peredano=3"
    assert "Передано администратору: 3 отзыва" in klient_sam.get(r.headers["location"]).text
    for m in ("ЛЕЧ", "ОПАС", "ГРУБ"):
        s = stroka(baza, m)
        assert (s["komu"], s["peredal"], s["peredano_kommentarij"], s["status"]) == (
            "administrator", "управляющий", "Общий КОММ", "otkryta"), m
        assert sroki.iz_iso(s["peredano_kogda"]) == SEJCHAS
    assert sroki.iz_iso(stroka(baza, "ОПАС")["srok"]) == SROK_PEREDACHI      # опасному - срок от передачи
    assert sroki.iz_iso(stroka(baza, "ГРУБ")["srok"]) == SROK_PEREDACHI      # срока не было - срок от передачи
    assert stroka(baza, "ПРЕД")["peredal"] is None                           # не отмеченный не тронут

    vse = klient_sam.get("/upravlyayushchij/vse").text
    def stroki_otzyva(otzyv_id):                                        # все строки этого отзыва во всех списках страницы
        return [vse[n:vse.index("</a>", n)] for n in
                (m.start() for m in re.finditer(f'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/{otzyv_id}"', vse))]
    for m in ("ЛЕЧ", "ОПАС", "ГРУБ"):
        assert stroki_otzyva(i[m]) and all("У администратора" in s for s in stroki_otzyva(i[m])), m  # «У администратора» (было «Передан администратору»)
    assert stroki_otzyva(i["ПРЕД"]) and not any("У администратора" in s for s in stroki_otzyva(i["ПРЕД"]))

    adm(klient_sam)
    spisok = klient_sam.get("/spisok").text
    # просроченная от управляющего (ЛЕЧ - прежний срок 29.11) стоит в «Просрочено», остальные - в «От управляющего»
    assert set(stroki_ids(spisok, "ot-upravlyayushchego")) == {i["ОПАС"], i["ГРУБ"]}
    assert i["ЛЕЧ"] in stroki_ids(spisok, "prosrocheno")
    assert "Общий КОММ" in klient_sam.get(f"/otzyv/{i['ЛЕЧ']}").text


def test_09_povtornaya_peredacha_ne_dubliruet(klient_sam, okruzhenie):
    baza = okruzhenie["baza"]
    i = ids(baza)
    upr(klient_sam)
    dannye = {"otzyv_id": [str(i["ПРЕД"])], "kommentarij": "Первый КОММ"}
    assert klient_sam.post("/upravlyayushchij/peredat-neskolko", data=dannye).status_code == 303
    assert klient_sam.post("/upravlyayushchij/peredat-neskolko",
                           data={"otzyv_id": [str(i["ПРЕД"])], "kommentarij": "Второй КОММ"}).status_code == 303
    zadachi = zadachi_otzyva(baza, i["ПРЕД"])
    assert len(zadachi) == 1 and zadachi[0]["peredano_kommentarij"] == "Второй КОММ"
    assert zadachi[0]["komu"] == "administrator"
    adm(klient_sam)
    t = klient_sam.get("/spisok").text                    # ПРЕД - со старым сроком 29.11: в «Просрочено»
    vse_ids = [x for kod in ("ot-upravlyayushchego", "prosrocheno") if f'id="spisok-{kod}"' in t for x in stroki_ids(t, kod)]
    assert vse_ids.count(i["ПРЕД"]) == 1


def test_10_massovaya_peredacha_proverki(klient_sam, okruzhenie):
    baza = okruzhenie["baza"]
    i = ids(baza)
    chuzhoj = dobavit_zadachu(baza, klinika_id=KLINIKA_B, tekst="ЧУЖ")
    upr(klient_sam)
    post = klient_sam.post
    # комментарий необязателен, но длиннее 1000 - отказ
    assert post("/upravlyayushchij/peredat-neskolko",
                data={"otzyv_id": [str(i["ЛЕЧ"])], "kommentarij": "я" * 1001}).status_code == 400
    assert post("/upravlyayushchij/peredat-neskolko", data={"kommentarij": "КОММ"}).status_code == 400
    assert post("/upravlyayushchij/peredat-neskolko",
                data={"otzyv_id": [str(i["ЛЕЧ"]), str(chuzhoj)], "kommentarij": "КОММ"}).status_code == 404
    assert post("/upravlyayushchij/peredat-neskolko", data={"otzyv_id": ["abc"], "kommentarij": "КОММ"}).status_code == 422
    assert stroka(baza, "ЛЕЧ")["peredal"] is None                      # при ошибке ничего не передано
    assert zadachi_otzyva(baza, chuzhoj)[0]["peredal"] is None
    adm(klient_sam)
    assert post("/upravlyayushchij/peredat-neskolko",
                data={"otzyv_id": [str(i["ЛЕЧ"])], "kommentarij": "КОММ"}).status_code == 403
    assert stroka(baza, "ЛЕЧ")["peredal"] is None


def test_12_pravila_hozyaina_i_tem_slovami():
    from kabinet import kopiya
    U, A = "upravlyayushchij", "administrator"
    assert kopiya.hozyain(U, []) == U and kopiya.hozyain(A, ["grubost"]) == U and kopiya.hozyain(A, ["rukovodstvo"]) == U
    for kody in ([], ["lechenie"], ["predlozhenie"], ["lechenie", "predlozhenie"], None):
        assert kopiya.hozyain(A, kody) == A, kody
    assert kopiya.pochemu_u_upravlyayushchego(U, ["grubost", "rukovodstvo", "lechenie"]) == [
        "Опасный отзыв", "Грубость", "Просят руководство"]
    assert kopiya._temy_slovami('["grubost", "Цены", "Цены"]', ["grubost"]) == ["Цены"]     # коды не выводятся
    assert kopiya._temy_slovami("битое", ["grubost"]) == ["Грубость"]  # «Грубость» (было «Жалоба на сотрудника»)
