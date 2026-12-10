"""План 02-01, задача 2: управляющий передаёт отзыв администратору; импорт переданное не трогает; карточка открывается."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import date, datetime

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import importer, obshchee, sroki

KLINIKA_A, KLINIKA_B = 1, 2
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
RANEE = "2026-11-30T10:00:00+05:00"
NE_RAZOBRAN = "не разобран (GigaChat не ответил) — проверьте"
KOMU_OPASNYJ = "УПРАВЛЯЮЩИЙ (опасный: вред здоровью)"
SROK_OPASNOGO = "без срока — напоминание"
SROK_OBYCHNYJ = "до конца следующего дня"
# действия форм администратора («izmenit» и «obratilsya» - общие)
OSHIBKI_FORM = ("opublikoval", "peredat")


@pytest.fixture
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


def zapros(baza, sql, *args):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(sql, args).fetchall()


def upr(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "управляющий", PAROL_UPRAV).status_code == 303


def adm(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


def zadacha(baza, otzyv_id):
    """Строка задачи словарём."""
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (otzyv_id,)).fetchone())


def peredat(klient, otzyv_id, kommentarij="Свяжитесь с пациентом сегодня"):
    return klient.post(f"/upravlyayushchij/otzyv/{otzyv_id}/peredat", data={"kommentarij": kommentarij})


def opasnyj(baza, **polya):
    return dobavit_zadachu(baza, komu="upravlyayushchij", srok_tekst=SROK_OPASNOGO, **polya)


# ---- записи jsonl для проверок импорта (как в tests/test_import.py) ----

def zapis(data, zvezd, tekst, srok, komu, pometki=None, otvet="Черновик", **dop):
    return {"data": data, "zvezd": str(zvezd), "tekst": tekst, "razbor": {"otsenka_po_tekstu": zvezd},
            "pometki": pometki or [], "put": "плохой", "komu": komu, "srok": srok, "temy": [], "opasnyj": [],
            "ushel": False, "otvet": otvet, **dop}


def klinika_a(okruzhenie, zapisi):
    """Подставляет клинике A свой jsonl; возвращает путь к файлу."""
    fajl = okruzhenie["papka"] / "a-peredacha.jsonl"
    fajl.write_text("".join(json.dumps(z, ensure_ascii=False) + "\n" for z in zapisi), encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"] = str(fajl)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    return fajl


def id_po_tekstu(baza, tekst):
    return zapros(baza, "SELECT id FROM otzyvy WHERE tekst = ?", tekst)[0][0]


# ---- передача ----

def test_01_peredacha_opasnogo(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный на передачу", opasnyj='["vred"]')
    upr(klient)
    r = peredat(klient, oid)
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij?peredano=1"
    z = zadacha(baza, oid)
    assert (z["komu"], z["status"], z["peredal"], z["peredano_kommentarij"]) == (
        "administrator", "otkryta", "управляющий", "Свяжитесь с пациентом сегодня")
    assert sroki.iz_iso(z["peredano_kogda"]) == SEJCHAS
    # срок администратору - до конца следующего календарного дня от передачи
    assert sroki.iz_iso(z["srok"]) == sroki.konec_dnya(date(2026, 12, 2)) and z["srok_polnyj"] is None
    assert zapros(baza, "SELECT komu FROM razbor WHERE otzyv_id = ?", oid)[0][0] == "upravlyayushchij"   # маршрут цепочки прежний


def test_01a_srok_administratoru_d11(klient, okruzhenie, vremya):
    """Срок - 23:59 следующего дня от момента передачи; у архивного опасного срока нет; у возвращённого срок прежний."""
    baza = okruzhenie["baza"]
    novyj = opasnyj(baza, tekst="Новый опасный D11", data="2026-11-20")
    arhivnyj = opasnyj(baza, tekst="Архивный опасный D11", data="2026-02-20", novyj=0, staryj=1)
    vernulsya = dobavit_zadachu(baza, tekst="Возвращённый D11", status="peredana", peredal="администратор",
                                peredano_kogda=RANEE, peredano_kommentarij="Причина", srok="2026-11-30T23:59:59+05:00")
    upr(klient)
    for oid in (novyj, arhivnyj, vernulsya):
        assert peredat(klient, oid).status_code == 303
    assert sroki.iz_iso(zadacha(baza, novyj)["srok"]) == sroki.konec_dnya(date(2026, 12, 2))      # срок от передачи, не от даты отзыва
    assert zadacha(baza, arhivnyj)["srok"] is None
    assert zadacha(baza, vernulsya)["srok"] == "2026-11-30T23:59:59+05:00"
    adm(klient)
    assert "Ответить до 02.12<" in klient.get("/spisok").text                                               # администратор видит свой срок


def test_02_komentarij_neobyazatelen(klient, okruzhenie, vremya):
    """Управляющий -> администратору: комментарий необязателен, ограничена только длина."""
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный без причины")
    upr(klient)
    assert 'id="peredat-kommentarij" name="kommentarij" rows="3" maxlength="1000"></textarea>' in klient.get(f"/otzyv/{oid}").text
    r = peredat(klient, oid, "я" * 1001)
    assert r.status_code == 400 and "Комментарий длиннее 1000 знаков" in r.text
    z = zadacha(baza, oid)
    assert z["komu"] == "upravlyayushchij" and z["peredal"] is None
    assert peredat(klient, oid, "   \n  ").status_code == 303           # пустой - можно
    assert zadacha(baza, oid)["komu"] == "administrator"
    assert peredat(klient, oid, "я" * 1000).status_code == 303          # ровно 1000 знаков допустимо


def test_03_peredannuyu_administratorom_mozhno_vernut(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    kw = dict(status="peredana", peredal="администратор", peredano_kogda=RANEE, peredano_kommentarij="Старая причина")
    obychnaya = dobavit_zadachu(baza, tekst="Передана №1", **kw)
    s_korotkim = dobavit_zadachu(baza, tekst="Передана №2", korotkij_opublikovan_kogda=RANEE, **kw)
    upr(klient)
    assert peredat(klient, obychnaya, "Новая причина").status_code == 303
    assert peredat(klient, s_korotkim, "Новая причина 2").status_code == 303
    z1, z2 = zadacha(baza, obychnaya), zadacha(baza, s_korotkim)
    assert (z1["status"], z1["komu"], z1["peredal"], z1["peredano_kommentarij"]) == (
        "otkryta", "administrator", "управляющий", "Новая причина")
    assert z2["status"] == "korotkij_opublikovan" and z2["peredal"] == "управляющий"
    assert sroki.iz_iso(z1["peredano_kogda"]) == SEJCHAS


def test_04_nelzya_peredat_chuzhoe_i_ne_svoe(klient, okruzhenie, vremya):
    # обычную и закрытую задачу своей клиники управляющий передать может
    # (проверки - tests/test_peredacha_vse_razbor.py); запрещены по-прежнему чужая клиника и роль администратора
    baza = okruzhenie["baza"]
    chuzhoj = opasnyj(baza, tekst="Чужой опасный", klinika_id=KLINIKA_B)
    svoj = opasnyj(baza, tekst="Свой опасный")
    upr(klient)
    assert peredat(klient, chuzhoj).status_code == 404
    assert zadacha(baza, chuzhoj)["komu"] == "upravlyayushchij"
    adm(klient)
    assert peredat(klient, svoj).status_code == 403
    assert zadacha(baza, svoj)["komu"] == "upravlyayushchij"


# ---- повторный импорт ----

def test_05_import_ne_menyaet_peredannoe(vremya, klient, okruzhenie):
    # «сейчас» зафиксировано: отзывы от 28.11 - новые (не старше 7 дней, importer.SVEZHIJ_DNEJ) в любой день прогона
    baza = okruzhenie["baza"]
    klinika_a(okruzhenie, [
        zapis("2026-11-28", 1, "Угрожал мне ОПАС", SROK_OPASNOGO, KOMU_OPASNYJ, opasnyj=["vred"]),
        zapis("2026-11-28", 2, "Обычный плохой ОБЫЧ", SROK_OBYCHNYJ, "координатор"),
    ])
    importer.importirovat_vse()
    opas, obych = id_po_tekstu(baza, "Угрожал мне ОПАС"), id_po_tekstu(baza, "Обычный плохой ОБЫЧ")
    assert zadacha(baza, opas)["komu"] == "upravlyayushchij" and zadacha(baza, obych)["srok"]
    upr(klient)
    assert peredat(klient, opas, "Причина ПРИЧ").status_code == 303
    do = zadacha(baza, opas)
    importer.importirovat_vse()
    posle = zadacha(baza, opas)
    assert posle == do
    assert (posle["komu"], posle["status"], posle["peredano_kommentarij"]) == ("administrator", "otkryta", "Причина ПРИЧ")
    assert posle["srok"] == do["srok"] and posle["srok"] and posle["srok_polnyj"] is None   # срок передачи импорт не пересчитал
    assert zadacha(baza, obych)["srok"]                                       # у непереданных сроки считаются, как раньше


def test_06_smena_daty_podklyucheniya_ne_menyaet_peredannoe(klient, okruzhenie):
    baza = okruzhenie["baza"]
    klinika_a(okruzhenie, [
        zapis("2026-11-28", 1, "Угрожал мне ОПАС", SROK_OPASNOGO, KOMU_OPASNYJ, opasnyj=["vred"]),
        zapis("2026-11-28", 2, "Обычный плохой ОБЫЧ", SROK_OBYCHNYJ, "координатор"),
    ])
    importer.importirovat_vse()
    opas, obych = id_po_tekstu(baza, "Угрожал мне ОПАС"), id_po_tekstu(baza, "Обычный плохой ОБЫЧ")
    upr(klient)
    assert peredat(klient, opas).status_code == 303
    do = zadacha(baza, opas)
    for data_podklyucheniya in ("2026-11-20", "2026-11-29"):          # отзыв остаётся новым / становится старым
        importer.importirovat_vse(podklyuchena=data_podklyucheniya)
        z = zadacha(baza, opas)
        assert z["srok"] == do["srok"] and z["srok_polnyj"] is None
        assert (z["komu"], z["status"], z["peredal"], z["peredano_kommentarij"], z["peredano_kogda"]) == (
            do["komu"], do["status"], do["peredal"], do["peredano_kommentarij"], do["peredano_kogda"])
    o = zadacha(baza, obych)                                           # у непереданной срок пересчитался: теперь старый
    assert o["staryj"] == 1 and o["srok"] is None


def test_07_zamena_ne_razobrannogo_ne_vozvrashchaet_upravlyayushchemu(klient, okruzhenie):
    baza = okruzhenie["baza"]
    fajl = klinika_a(okruzhenie, [zapis("2026-11-28", 1, "Не разобран ОПАС", SROK_OPASNOGO, KOMU_OPASNYJ,
                                        pometki=[NE_RAZOBRAN], otvet="", opasnyj=["vred"])])
    importer.importirovat_vse()
    oid = id_po_tekstu(baza, "Не разобран ОПАС")
    assert zapros(baza, "SELECT ne_razobran FROM razbor WHERE otzyv_id = ?", oid)[0][0] == 1
    upr(klient)
    assert peredat(klient, oid, "Причина ПРИЧ").status_code == 303
    razobrannyj = zapis("2026-11-28", 1, "Не разобран ОПАС", SROK_OPASNOGO, KOMU_OPASNYJ, otvet="Новый ответ ПОСЛЕ", opasnyj=["vred"])
    fajl.write_text(json.dumps(razobrannyj, ensure_ascii=False) + "\n", encoding="utf-8")
    assert sum(i["obnovleno"] for i in importer.importirovat_vse()) == 1
    assert zapros(baza, "SELECT ne_razobran FROM razbor WHERE otzyv_id = ?", oid)[0][0] == 0
    assert zapros(baza, "SELECT otvet FROM otvety WHERE otzyv_id = ?", oid)[0][0] == "Новый ответ ПОСЛЕ"
    z = zadacha(baza, oid)
    assert (z["komu"], z["peredal"], z["status"]) == ("administrator", "управляющий", "otkryta")


# ---- карточка ----

def test_08_upravlyayushchij_otkryvaet_kartochki_svoej_kliniki(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Передаваемый опасный ПЕРЕД")
    obychnyj = dobavit_zadachu(baza, tekst="Обычная задача администратора ОБЫЧ")
    chuzhoj = dobavit_zadachu(baza, tekst="Чужой отзыв ЧУЖ", klinika_id=KLINIKA_B)
    upr(klient)
    assert peredat(klient, oid).status_code == 303
    for otzyv, tekst in ((oid, "Передаваемый опасный ПЕРЕД"), (obychnyj, "Обычная задача администратора ОБЫЧ")):
        r = klient.get(f"/otzyv/{otzyv}")
        assert r.status_code == 200 and tekst in r.text
        for deistvie in OSHIBKI_FORM:         # формы администратора: action="/otzyv/{id}/…" (у управляющего адреса /upravlyayushchij/otzyv/…)
            assert f'action="/otzyv/{otzyv}/{deistvie}"' not in r.text
        # «Изменить» черновика - и управляющему
        assert f'action="/otzyv/{otzyv}/izmenit"' in r.text and "data-izmenit" in r.text
    assert klient.get(f"/otzyv/{chuzhoj}").status_code == 404


def test_09_administrator_vidit_opasnyj_tolko_posle_peredachi(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный до передачи ДО")
    adm(klient)
    # до передачи карточка открывается администратору только для чтения
    t = klient.get(f"/otzyv/{oid}").text
    assert "Опасный до передачи ДО" in t and f'action="/otzyv/{oid}/opublikoval"' not in t and "data-izmenit" not in t
    upr(klient)
    assert peredat(klient, oid).status_code == 303
    adm(klient)
    t = klient.get(f"/otzyv/{oid}").text                         # после передачи - его задача, с действиями
    assert f'action="/otzyv/{oid}/opublikoval"' in t and "data-izmenit" in t


# ---- панель ----

def test_10_forma_peredachi_u_kazhdogo_elementa(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    a = opasnyj(baza, tekst="Опасный с формой А")
    b = dobavit_zadachu(baza, tekst="Переданный с формой Б", status="peredana", peredal="администратор",
                        peredano_kogda=RANEE, peredano_kommentarij="Причина")
    upr(klient)
    t = klient.get("/upravlyayushchij").text
    assert 'action="/upravlyayushchij/otzyv/' not in t               # на экране форм нет, они в карточке
    for otzyv in (a, b):
        karta = klient.get(f"/otzyv/{otzyv}").text
        assert f'action="/upravlyayushchij/otzyv/{otzyv}/peredat"' in karta
        assert "Передать администратору" in karta and 'name="kommentarij"' in karta and "required" in karta
